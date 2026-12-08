import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, call
from uuid import UUID, uuid4

from api.domains.events.handlers import EventHandlerRegistry
from api.domains.events.models import EventDeliveryDeadLetterReason
from api.domains.events.repository import OutboxMessageRepository


class FakeProcessor:
    def __init__(self):
        self.processed: list[UUID] = []

    def process(self, delivery_id: UUID) -> bool:
        self.processed.append(delivery_id)
        return True


class FakeRepository:
    def __init__(self):
        self.dead_lettered = []

    def mark_delivery_dead_lettered(self, delivery_id, *, reason, error):
        self.dead_lettered.append((delivery_id, reason, error))


def test_process_event_delivery_invokes_processor_with_delivery_id(monkeypatch):
    from api.domains.events import worker

    processor = FakeProcessor()
    monkeypatch.setattr(worker, "_processor", lambda: processor)
    delivery_id = uuid4()

    result = worker.process_event_delivery(delivery_id)

    assert result is True
    assert processor.processed == [delivery_id]


def test_handle_retry_exhausted_marks_delivery_dead_lettered(monkeypatch):
    from api.domains.events import worker

    repository = FakeRepository()
    monkeypatch.setattr(worker, "_repository", lambda: repository)
    delivery_id = uuid4()

    worker.handle_retry_exhausted({"args": [str(delivery_id), {"source": "test"}]}, retries=3)

    assert repository.dead_lettered == [
        (
            delivery_id,
            EventDeliveryDeadLetterReason.RETRY_EXHAUSTED,
            f"Dramatiq retries exhausted for Event Delivery {delivery_id} after 3 retries",
        )
    ]


def test_handle_retry_exhausted_without_delivery_id_is_a_noop(monkeypatch):
    from api.domains.events import worker

    repository = FakeRepository()
    monkeypatch.setattr(worker, "_repository", lambda: repository)

    worker.handle_retry_exhausted({"args": []}, retries=None)

    assert repository.dead_lettered == []


def test_worker_reuses_one_injector_across_messages(monkeypatch):
    from api.domains.events import worker

    repository = Mock(spec=OutboxMessageRepository)
    repository.get_delivery.return_value = None
    handlers = EventHandlerRegistry()
    injector = Mock()
    injector.get.side_effect = {OutboxMessageRepository: repository, EventHandlerRegistry: handlers}.__getitem__
    factory = Mock(return_value=injector)
    monkeypatch.setattr(worker, "_injector", None, raising=False)
    monkeypatch.setattr(worker, "create_injector", factory)

    delivery_ids = [uuid4() for _ in range(20)]
    for delivery_id in delivery_ids:
        assert worker.process_event_delivery(delivery_id) is False
    worker.handle_retry_exhausted({"args": [str(delivery_ids[0])]}, retries=3)

    assert repository.get_delivery.call_args_list == [call(delivery_id) for delivery_id in delivery_ids]
    repository.mark_delivery_dead_lettered.assert_called_once()
    factory.assert_called_once_with()


def test_importing_worker_does_not_create_a_database_engine():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
from unittest.mock import patch

with patch("sqlalchemy.create_engine", side_effect=AssertionError("DB engine created during import")) as create_engine:
    import api.domains.events.worker

create_engine.assert_not_called()
""",
        ],
        cwd=Path(__file__).resolve().parents[3],
        check=True,
        timeout=30,
    )
