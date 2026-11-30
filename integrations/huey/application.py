"""Small ledger application driven by an unmodified SqliteHuey consumer."""

import json
import os
import threading
import time

from huey import SqliteHuey

from recovery_lab.ledger_outbox import LedgerOutbox


def build(work, strategy, scenario, phase):
    queue = SqliteHuey("recovery-ledger", filename=str(work / "queue.sqlite"), fsync=True)
    ledger = LedgerOutbox(work / "ledger.sqlite")
    lock = threading.Lock()

    def event(name, **data):
        with lock, (work / f"{phase}-events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"event": name, **data}) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def gate(boundary):
        if phase == "initial" and scenario == boundary:
            event("gate", boundary=boundary)
            (work / "gate.json").write_text(json.dumps({"boundary": boundary}), encoding="utf-8")
            # Parent observes the gate and kills the entire consumer process.
            threading.Event().wait()

    @queue.task(retries=1)
    def credit(operation, amount):
        event("task_started", operation=operation, amount=amount)
        gate("before_effect")
        if scenario == "concurrent":
            # Both workers must enter before either tries the ledger transaction.
            barrier.wait(timeout=15)
        apply = ledger.apply if strategy == "durable" else ledger.apply_blind
        receipt = apply(operation, amount, before_commit=lambda: gate("inside_transaction"))
        event("effect_returned", operation=operation, receipt=receipt)
        gate("after_commit")
        return receipt

    barrier = threading.Barrier(2)

    @queue.task()
    def probe():
        event("probe_completed")
        return "consumer-responsive"

    return queue, ledger, credit, probe, event


def consume(queue, targets, work, phase, workers=1):
    consumer = queue.create_consumer(
        workers=workers,
        worker_type="thread",
        periodic=False,
        initial_delay=0.01,
        max_delay=0.05,
        shutdown_timeout=5,
    )
    consumer.start()
    try:
        deadline = time.monotonic() + 30
        while not all(queue.result(task_id, preserve=True) is not None for task_id in targets):
            if time.monotonic() > deadline:
                raise TimeoutError("consumer did not finish its target tasks")
            time.sleep(0.01)
    finally:
        consumer.stop(graceful=True)
    results = {task_id: queue.result(task_id, preserve=True) for task_id in targets}
    (work / f"{phase}-results.json").write_text(json.dumps(results), encoding="utf-8")
