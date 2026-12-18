"""Tests for apps/async-worker/async_worker/services/file_id_consumer.py"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def reset_module_state():
    """Reset module-level global state before each test."""
    from async_worker.services import file_id_consumer as fic

    fic._redis = None
    fic._consumer_task = None
    yield
    fic._redis = None
    fic._consumer_task = None


@pytest.fixture
def mock_redis():
    r = AsyncMock()
    r.brpop = AsyncMock()
    r.lpush = AsyncMock()
    r.aclose = AsyncMock()
    return r


def _make_payload(metadata_url="https://example.com/post/1", file_id_updates=None):
    """Create a JSON-encoded file_id update payload."""
    if file_id_updates is None:
        file_id_updates = [
            {
                "url": "https://img.com/1.jpg",
                "media_type": "image",
                "telegram_file_id": "AgACAgI123",
            },
        ]
    return json.dumps(
        {
            "metadata_url": metadata_url,
            "file_id_updates": file_id_updates,
        },
        ensure_ascii=False,
    )


# ---------------------------------------------------------------------------
# _get_redis
# ---------------------------------------------------------------------------


class TestGetRedis:
    @pytest.mark.asyncio
    async def test_creates_connection(self, mock_redis):
        with patch(
            "async_worker.services.file_id_consumer.aioredis.from_url",
            return_value=mock_redis,
        ):
            from async_worker.services.file_id_consumer import _get_redis

            r = await _get_redis()
            assert r is mock_redis

    @pytest.mark.asyncio
    async def test_reuses_connection(self, mock_redis):
        with patch(
            "async_worker.services.file_id_consumer.aioredis.from_url",
            return_value=mock_redis,
        ) as mock_from_url:
            from async_worker.services.file_id_consumer import _get_redis

            r1 = await _get_redis()
            r2 = await _get_redis()
            assert r1 is r2
            mock_from_url.assert_called_once()


# ---------------------------------------------------------------------------
# _process_file_id_update
# ---------------------------------------------------------------------------


class TestProcessFileIdUpdate:
    @pytest.mark.asyncio
    async def test_updates_matching_media_file(self):
        from async_worker.services.file_id_consumer import _process_file_id_update

        # Create a mock Metadata document with media_files
        mock_mf = MagicMock()
        mock_mf.url = "https://img.com/1.jpg"
        mock_mf.telegram_file_ids = None

        mock_doc = MagicMock()
        mock_doc.media_files = [mock_mf]
        mock_doc.save = AsyncMock()

        mock_query = MagicMock()
        mock_query.sort = MagicMock(return_value=mock_query)
        mock_query.limit = MagicMock(return_value=mock_query)
        mock_query.first_or_none = AsyncMock(return_value=mock_doc)

        with patch(
            "fastfetchbot_shared.database.mongodb.models.metadata.Metadata"
        ) as MockMetadata:
            MockMetadata.find = MagicMock(return_value=mock_query)
            MockMetadata.url = "url"

            await _process_file_id_update(
                {
                    "metadata_url": "https://example.com/post/1",
                    "bot_id": 111,
                    "file_id_updates": [
                        {
                            "url": "https://img.com/1.jpg",
                            "media_type": "image",
                            "telegram_file_id": "AgACAgI123",
                        },
                    ],
                }
            )

        assert mock_mf.telegram_file_ids == {"111": "AgACAgI123"}
        mock_doc.save.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_updates_video_dimensions_with_file_id(self):
        from async_worker.services.file_id_consumer import _process_file_id_update

        mock_mf = MagicMock()
        mock_mf.url = "https://vid.com/v.mp4"
        mock_mf.telegram_file_ids = None
        mock_mf.width = None
        mock_mf.height = None
        mock_mf.duration = None

        mock_doc = MagicMock()
        mock_doc.media_files = [mock_mf]
        mock_doc.save = AsyncMock()

        mock_query = MagicMock()
        mock_query.sort = MagicMock(return_value=mock_query)
        mock_query.limit = MagicMock(return_value=mock_query)
        mock_query.first_or_none = AsyncMock(return_value=mock_doc)

        with patch(
            "fastfetchbot_shared.database.mongodb.models.metadata.Metadata"
        ) as MockMetadata:
            MockMetadata.find = MagicMock(return_value=mock_query)
            MockMetadata.url = "url"

            await _process_file_id_update(
                {
                    "metadata_url": "https://example.com/post/1",
                    "bot_id": 111,
                    "file_id_updates": [
                        {
                            "url": "https://vid.com/v.mp4",
                            "media_type": "video",
                            "telegram_file_id": "BAACAgI456",
                            "width": 720,
                            "height": 1280,
                            "duration": 14,
                        },
                    ],
                }
            )

        assert mock_mf.telegram_file_ids == {"111": "BAACAgI456"}
        assert mock_mf.width == 720
        assert mock_mf.height == 1280
        assert mock_mf.duration == 14
        mock_doc.save.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_skips_already_set_file_id(self):
        from async_worker.services.file_id_consumer import _process_file_id_update

        mock_mf = MagicMock()
        mock_mf.url = "https://img.com/1.jpg"
        mock_mf.telegram_file_ids = {"111": "existing_id"}  # already set

        mock_doc = MagicMock()
        mock_doc.media_files = [mock_mf]
        mock_doc.save = AsyncMock()

        mock_query = MagicMock()
        mock_query.sort = MagicMock(return_value=mock_query)
        mock_query.limit = MagicMock(return_value=mock_query)
        mock_query.first_or_none = AsyncMock(return_value=mock_doc)

        with patch(
            "fastfetchbot_shared.database.mongodb.models.metadata.Metadata"
        ) as MockMetadata:
            MockMetadata.find = MagicMock(return_value=mock_query)
            MockMetadata.url = "url"

            await _process_file_id_update(
                {
                    "metadata_url": "https://example.com/post/1",
                    "bot_id": 111,
                    "file_id_updates": [
                        {
                            "url": "https://img.com/1.jpg",
                            "media_type": "image",
                            "telegram_file_id": "new_id",
                        },
                    ],
                }
            )

        # Should not overwrite existing file_id
        assert mock_mf.telegram_file_ids == {"111": "existing_id"}
        # No changes → should not save
        mock_doc.save.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_no_save_when_no_match(self):
        from async_worker.services.file_id_consumer import _process_file_id_update

        mock_mf = MagicMock()
        mock_mf.url = "https://other.com/2.jpg"  # different URL
        mock_mf.telegram_file_ids = None

        mock_doc = MagicMock()
        mock_doc.media_files = [mock_mf]
        mock_doc.save = AsyncMock()

        mock_query = MagicMock()
        mock_query.sort = MagicMock(return_value=mock_query)
        mock_query.limit = MagicMock(return_value=mock_query)
        mock_query.first_or_none = AsyncMock(return_value=mock_doc)

        with patch(
            "fastfetchbot_shared.database.mongodb.models.metadata.Metadata"
        ) as MockMetadata:
            MockMetadata.find = MagicMock(return_value=mock_query)
            MockMetadata.url = "url"

            await _process_file_id_update(
                {
                    "metadata_url": "https://example.com/post/1",
                    "bot_id": 111,
                    "file_id_updates": [
                        {
                            "url": "https://img.com/1.jpg",
                            "media_type": "image",
                            "telegram_file_id": "AgACAgI123",
                        },
                    ],
                }
            )

        mock_doc.save.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_handles_no_document_found(self):
        from async_worker.services.file_id_consumer import _process_file_id_update

        mock_query = MagicMock()
        mock_query.sort = MagicMock(return_value=mock_query)
        mock_query.limit = MagicMock(return_value=mock_query)
        mock_query.first_or_none = AsyncMock(return_value=None)

        with patch(
            "fastfetchbot_shared.database.mongodb.models.metadata.Metadata"
        ) as MockMetadata:
            MockMetadata.find = MagicMock(return_value=mock_query)
            MockMetadata.url = "url"

            # Should not raise
            await _process_file_id_update(
                {
                    "metadata_url": "https://example.com/missing",
                    "bot_id": 111,
                    "file_id_updates": [
                        {
                            "url": "https://img.com/1.jpg",
                            "media_type": "image",
                            "telegram_file_id": "AgACAgI123",
                        },
                    ],
                }
            )

    @pytest.mark.asyncio
    async def test_handles_empty_payload(self):
        from async_worker.services.file_id_consumer import _process_file_id_update

        # Should not raise with empty/missing fields
        await _process_file_id_update({"metadata_url": "", "file_id_updates": []})
        await _process_file_id_update({})

    @pytest.mark.asyncio
    async def test_updates_multiple_media_files(self):
        from async_worker.services.file_id_consumer import _process_file_id_update

        mock_mf1 = MagicMock()
        mock_mf1.url = "https://img.com/1.jpg"
        mock_mf1.telegram_file_ids = None

        mock_mf2 = MagicMock()
        mock_mf2.url = "https://vid.com/v.mp4"
        mock_mf2.telegram_file_ids = None

        mock_doc = MagicMock()
        mock_doc.media_files = [mock_mf1, mock_mf2]
        mock_doc.save = AsyncMock()

        mock_query = MagicMock()
        mock_query.sort = MagicMock(return_value=mock_query)
        mock_query.limit = MagicMock(return_value=mock_query)
        mock_query.first_or_none = AsyncMock(return_value=mock_doc)

        with patch(
            "fastfetchbot_shared.database.mongodb.models.metadata.Metadata"
        ) as MockMetadata:
            MockMetadata.find = MagicMock(return_value=mock_query)
            MockMetadata.url = "url"

            await _process_file_id_update(
                {
                    "metadata_url": "https://example.com/post/1",
                    "bot_id": 111,
                    "file_id_updates": [
                        {
                            "url": "https://img.com/1.jpg",
                            "media_type": "image",
                            "telegram_file_id": "photo_id",
                        },
                        {
                            "url": "https://vid.com/v.mp4",
                            "media_type": "video",
                            "telegram_file_id": "video_id",
                        },
                    ],
                }
            )

        assert mock_mf1.telegram_file_ids == {"111": "photo_id"}
        assert mock_mf2.telegram_file_ids == {"111": "video_id"}
        mock_doc.save.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("bot_id", "expected"),
        [
            (222, {"111": "first_bot_id", "222": "new_id"}),
            (None, {"111": "first_bot_id"}),  # sender unknown: the file_id is unusable
        ],
    )
    async def test_file_ids_are_kept_per_bot(self, bot_id, expected):
        from async_worker.services.file_id_consumer import _process_file_id_update

        media_file = MagicMock(
            url="https://img.com/1.jpg", telegram_file_ids={"111": "first_bot_id"}
        )
        doc = MagicMock(media_files=[media_file], save=AsyncMock())
        query = MagicMock(first_or_none=AsyncMock(return_value=doc))
        query.sort.return_value = query.limit.return_value = query
        payload = {
            "metadata_url": "https://example.com/post/1",
            "file_id_updates": [
                {
                    "url": "https://img.com/1.jpg",
                    "media_type": "image",
                    "telegram_file_id": "new_id",
                }
            ],
        }
        if bot_id is not None:
            payload["bot_id"] = bot_id

        with patch(
            "fastfetchbot_shared.database.mongodb.models.metadata.Metadata"
        ) as MockMetadata:
            MockMetadata.find.return_value = query
            await _process_file_id_update(payload)

        assert media_file.telegram_file_ids == expected
        assert doc.save.await_count == (bot_id is not None)


# ---------------------------------------------------------------------------
# _consume_loop
# ---------------------------------------------------------------------------


class TestConsumeLoop:
    @pytest.mark.asyncio
    async def test_processes_valid_payload(self, mock_redis):
        payload = _make_payload()
        call_count = 0

        async def brpop_side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return ("fileid:updates", payload)
            raise asyncio.CancelledError()

        mock_redis.brpop = AsyncMock(side_effect=brpop_side_effect)

        with (
            patch(
                "async_worker.services.file_id_consumer.aioredis.from_url",
                return_value=mock_redis,
            ),
            patch(
                "async_worker.services.file_id_consumer._process_file_id_update",
                new_callable=AsyncMock,
            ) as mock_process,
        ):
            from async_worker.services.file_id_consumer import _consume_loop

            await _consume_loop()

            mock_process.assert_awaited_once()
            call_args = mock_process.call_args[0][0]
            assert call_args["metadata_url"] == "https://example.com/post/1"

    @pytest.mark.asyncio
    async def test_malformed_json_goes_to_dlq(self, mock_redis):
        """Malformed JSON should be moved to the dead-letter queue, not requeued."""
        call_count = 0

        async def brpop_side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return ("fileid:updates", "NOT-VALID-JSON{{{")
            raise asyncio.CancelledError()

        mock_redis.brpop = AsyncMock(side_effect=brpop_side_effect)

        with patch(
            "async_worker.services.file_id_consumer.aioredis.from_url",
            return_value=mock_redis,
        ):
            from async_worker.services.file_id_consumer import _consume_loop

            await _consume_loop()

        # Should have pushed to DLQ, not the main queue
        mock_redis.lpush.assert_awaited_once()
        dlq_key = mock_redis.lpush.call_args[0][0]
        assert dlq_key == "fileid:updates:dlq"

    @pytest.mark.asyncio
    async def test_transient_error_requeues_payload(self, mock_redis):
        """A DB/IO error during processing should requeue the payload for retry."""
        payload = _make_payload()
        call_count = 0

        async def brpop_side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return ("fileid:updates", payload)
            raise asyncio.CancelledError()

        mock_redis.brpop = AsyncMock(side_effect=brpop_side_effect)

        with (
            patch(
                "async_worker.services.file_id_consumer.aioredis.from_url",
                return_value=mock_redis,
            ),
            patch(
                "async_worker.services.file_id_consumer._process_file_id_update",
                new_callable=AsyncMock,
                side_effect=RuntimeError("MongoDB down"),
            ),
        ):
            from async_worker.services.file_id_consumer import _consume_loop

            await _consume_loop()

        # Should have requeued to the main queue with _retry_count stamped
        mock_redis.lpush.assert_awaited_once()
        requeue_key = mock_redis.lpush.call_args[0][0]
        assert requeue_key == "fileid:updates"
        requeued = json.loads(mock_redis.lpush.call_args[0][1])
        assert requeued["_retry_count"] == 1
        assert requeued["metadata_url"] == "https://example.com/post/1"

    @pytest.mark.asyncio
    async def test_max_retries_exceeded_goes_to_dlq(self, mock_redis):
        """After _MAX_RETRIES failures, the payload should go to DLQ."""
        payload_dict = json.loads(_make_payload())
        payload_dict["_retry_count"] = 3  # already at max
        payload = json.dumps(payload_dict, ensure_ascii=False)
        call_count = 0

        async def brpop_side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return ("fileid:updates", payload)
            raise asyncio.CancelledError()

        mock_redis.brpop = AsyncMock(side_effect=brpop_side_effect)

        with (
            patch(
                "async_worker.services.file_id_consumer.aioredis.from_url",
                return_value=mock_redis,
            ),
            patch(
                "async_worker.services.file_id_consumer._process_file_id_update",
                new_callable=AsyncMock,
                side_effect=RuntimeError("still failing"),
            ),
        ):
            from async_worker.services.file_id_consumer import _consume_loop

            await _consume_loop()

        # Should go to DLQ, not requeued
        mock_redis.lpush.assert_awaited_once()
        dlq_key = mock_redis.lpush.call_args[0][0]
        assert dlq_key == "fileid:updates:dlq"

    @pytest.mark.asyncio
    async def test_shutdown_requeues_in_flight_payload(self, mock_redis):
        """If CancelledError hits after BRPOP but before processing completes,
        the payload should be requeued."""
        payload = _make_payload()

        async def brpop_side_effect(*args, **kwargs):
            return ("fileid:updates", payload)

        mock_redis.brpop = AsyncMock(side_effect=brpop_side_effect)

        async def process_side_effect(p):
            raise asyncio.CancelledError()

        with (
            patch(
                "async_worker.services.file_id_consumer.aioredis.from_url",
                return_value=mock_redis,
            ),
            patch(
                "async_worker.services.file_id_consumer._process_file_id_update",
                new_callable=AsyncMock,
                side_effect=process_side_effect,
            ),
        ):
            from async_worker.services.file_id_consumer import _consume_loop

            await _consume_loop()

        # Payload should have been requeued before shutdown
        mock_redis.lpush.assert_awaited_once()
        requeue_key = mock_redis.lpush.call_args[0][0]
        assert requeue_key == "fileid:updates"

    @pytest.mark.asyncio
    async def test_brpop_none_continues(self, mock_redis):
        call_count = 0

        async def brpop_side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                return None
            raise asyncio.CancelledError()

        mock_redis.brpop = AsyncMock(side_effect=brpop_side_effect)

        with patch(
            "async_worker.services.file_id_consumer.aioredis.from_url",
            return_value=mock_redis,
        ):
            from async_worker.services.file_id_consumer import _consume_loop

            await _consume_loop()

        assert call_count == 3


# ---------------------------------------------------------------------------
# start / stop
# ---------------------------------------------------------------------------


class TestStartStop:
    @pytest.mark.asyncio
    async def test_start_creates_task(self, mock_redis):
        from async_worker.services import file_id_consumer as fic

        with patch.object(
            fic,
            "_consume_loop",
            new_callable=AsyncMock,
        ):
            await fic.start()
            assert fic._consumer_task is not None
            await fic.stop()

    @pytest.mark.asyncio
    async def test_start_idempotent(self):
        from async_worker.services import file_id_consumer as fic

        fake_task = MagicMock()
        fic._consumer_task = fake_task

        await fic.start()
        assert fic._consumer_task is fake_task
        fic._consumer_task = None

    @pytest.mark.asyncio
    async def test_stop_cancels_task(self, mock_redis):
        from async_worker.services import file_id_consumer as fic

        async def _noop():
            try:
                await asyncio.sleep(999)
            except asyncio.CancelledError:
                pass

        task = asyncio.create_task(_noop())
        fic._consumer_task = task
        fic._redis = mock_redis

        await fic.stop()

        assert task.cancelled() or task.done()
        mock_redis.aclose.assert_awaited_once()
        assert fic._consumer_task is None
        assert fic._redis is None

    @pytest.mark.asyncio
    async def test_stop_when_not_running(self):
        from async_worker.services import file_id_consumer as fic

        fic._consumer_task = None
        fic._redis = None
        await fic.stop()  # should not raise
