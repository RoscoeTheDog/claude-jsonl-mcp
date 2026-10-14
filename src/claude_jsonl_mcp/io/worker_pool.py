# [TEMPLATE:FILE id=01KR6N6EM3KZXNXM9GV3PJQK3K]
"""
Worker pool for parallel async task execution with configurable concurrency.

Provides a generic WorkerPool that manages parallel execution of any async
task using asyncio.Semaphore for concurrency control. Pattern 3 in
templates/server/BACKGROUND_TASKS.template.md: "Batch Jobs with Progress
Tracking" (complementary to Pattern 1 registry-based background tasks).

Example:
    >>> pool = WorkerPool(max_workers=4)
    >>> async def fetch_task(item_id: str) -> dict:
    ...     return await fetch_resource(item_id)
    >>> result = await pool.process_batch(["id1", "id2"], fetch_task)
    >>> print(f"Success rate: {result.success_rate}%")
"""

from __future__ import annotations

import asyncio
from loguru import logger
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Coroutine, Generic, TypeVar


T = TypeVar("T")
R = TypeVar("R")


@dataclass
class TaskResult(Generic[R]):
    """Result of a single task execution.

    Attributes:
        success: Whether the task completed successfully.
        result: The task result if successful, None otherwise.
        error: Error message if task failed.
        duration_ms: Task execution time in milliseconds.
    """

    success: bool
    result: R | None = None
    error: str | None = None
    duration_ms: float = 0.0


@dataclass
class BatchResult(Generic[R]):
    """Result of a batch of task executions.

    Attributes:
        total: Total number of tasks submitted.
        successful: Number of successful tasks.
        failed: Number of failed tasks.
        results: List of individual task results.
        duration_ms: Total batch execution time.
    """

    total: int = 0
    successful: int = 0
    failed: int = 0
    results: list[TaskResult[R]] = field(default_factory=list)
    duration_ms: float = 0.0

    @property
    def success_rate(self) -> float:
        """Calculate success rate as percentage."""
        if self.total == 0:
            return 0.0
        return (self.successful / self.total) * 100.0


class WorkerPool:
    """
    Worker pool for parallel async task execution.

    Uses asyncio.Semaphore to limit concurrent execution to a
    configurable number of workers.

    Attributes:
        max_workers: Maximum concurrent tasks.

    Example:
        >>> pool = WorkerPool(max_workers=4)
        >>> results = await pool.process_batch(
        ...     items=["item1", "item2", "item3"],
        ...     task_fn=process_item,
        ... )
        >>> print(f"Success rate: {results.success_rate}%")
    """

    def __init__(
        self,
        max_workers: int = 4,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> None:
        """
        Initialize the worker pool.

        Args:
            max_workers: Maximum concurrent tasks (default: 4).
            progress_callback: Optional callback(completed, total) for progress updates.
        """
        if max_workers < 1:
            raise ValueError("max_workers must be at least 1")

        self._max_workers = max_workers
        self._semaphore = asyncio.Semaphore(max_workers)
        self._progress_callback = progress_callback
        self._completed_count = 0
        self._lock = asyncio.Lock()
        self._shutdown_requested = False

        logger.info(f"WorkerPool initialized with {max_workers} workers")

    @property
    def max_workers(self) -> int:
        """Get the maximum worker count."""
        return self._max_workers

    async def process_batch(
        self,
        items: list[T],
        task_fn: Callable[[T], Coroutine[Any, Any, R]],
        continue_on_error: bool = True,
    ) -> BatchResult[R]:
        """
        Process a batch of items through the worker pool.

        Args:
            items: List of items to process.
            task_fn: Async function that processes a single item.
            continue_on_error: If True, continue processing after failures.
                             If False, stop on first failure.

        Returns:
            BatchResult with aggregated results.

        Example:
            >>> async def fetch(item_id: str) -> dict:
            ...     return await fetch_resource(item_id)
            >>> result = await pool.process_batch(item_ids, fetch)
        """
        if not items:
            return BatchResult(total=0)

        start_time = datetime.now()
        self._completed_count = 0
        self._shutdown_requested = False
        total = len(items)

        logger.debug(f"Starting batch of {total} items with {self._max_workers} workers")

        if continue_on_error:
            # Use gather with return_exceptions
            results = await self._process_with_gather(items, task_fn, total)
        else:
            # Use wait with FIRST_EXCEPTION
            results = await self._process_with_early_exit(items, task_fn, total)

        # Aggregate results
        batch_result = BatchResult[R](total=total, results=results)
        for r in results:
            if r.success:
                batch_result.successful += 1
            else:
                batch_result.failed += 1

        batch_result.duration_ms = (datetime.now() - start_time).total_seconds() * 1000

        logger.debug(f"Batch complete: {batch_result.successful}/{batch_result.total} successful in {batch_result.duration_ms:.2f}ms")

        return batch_result

    async def _process_with_gather(
        self,
        items: list[T],
        task_fn: Callable[[T], Coroutine[Any, Any, R]],
        total: int,
    ) -> list[TaskResult[R]]:
        """Process items using asyncio.gather with return_exceptions=True."""

        async def wrapped_task(item: T) -> TaskResult[R]:
            async with self._semaphore:
                if self._shutdown_requested:
                    return TaskResult(
                        success=False,
                        error="Shutdown requested",
                    )

                start = datetime.now()
                try:
                    result = await task_fn(item)
                    duration = (datetime.now() - start).total_seconds() * 1000
                    await self._report_progress(total)
                    return TaskResult(
                        success=True,
                        result=result,
                        duration_ms=duration,
                    )
                except Exception as e:
                    duration = (datetime.now() - start).total_seconds() * 1000
                    await self._report_progress(total)
                    return TaskResult(
                        success=False,
                        error=str(e),
                        duration_ms=duration,
                    )

        tasks = [wrapped_task(item) for item in items]
        return await asyncio.gather(*tasks)

    async def _process_with_early_exit(
        self,
        items: list[T],
        task_fn: Callable[[T], Coroutine[Any, Any, R]],
        total: int,
    ) -> list[TaskResult[R]]:
        """Process items and stop on first failure."""

        async def wrapped_task(item: T, index: int) -> tuple[int, TaskResult[R]]:
            async with self._semaphore:
                if self._shutdown_requested:
                    return index, TaskResult(success=False, error="Shutdown requested")

                start = datetime.now()
                try:
                    result = await task_fn(item)
                    duration = (datetime.now() - start).total_seconds() * 1000
                    await self._report_progress(total)
                    return index, TaskResult(success=True, result=result, duration_ms=duration)
                except Exception as e:
                    duration = (datetime.now() - start).total_seconds() * 1000
                    return index, TaskResult(success=False, error=str(e), duration_ms=duration)

        # Create tasks
        tasks = {asyncio.create_task(wrapped_task(item, i)): i for i, item in enumerate(items)}
        results_dict: dict[int, TaskResult[R]] = {}

        pending = set(tasks.keys())
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)

            for task in done:
                try:
                    idx, result = task.result()
                    results_dict[idx] = result

                    if not result.success:
                        # Signal shutdown and cancel pending
                        self._shutdown_requested = True
                        for p in pending:
                            p.cancel()

                        # Fill remaining with cancelled status
                        for remaining_idx in range(total):
                            if remaining_idx not in results_dict:
                                results_dict[remaining_idx] = TaskResult(
                                    success=False,
                                    error="Cancelled due to earlier failure",
                                )
                        break

                except asyncio.CancelledError:
                    # Task was cancelled
                    pass

            if self._shutdown_requested:
                break

        # Convert dict to ordered list
        return [results_dict.get(i, TaskResult(success=False, error="Unknown")) for i in range(total)]

    async def _report_progress(self, total: int) -> None:
        """Update progress counter and invoke callback if set."""
        async with self._lock:
            self._completed_count += 1
            if self._progress_callback:
                try:
                    self._progress_callback(self._completed_count, total)
                except Exception as e:
                    logger.debug(f"Progress callback error: {e}")

    def request_shutdown(self) -> None:
        """Request graceful shutdown of in-progress batch."""
        self._shutdown_requested = True
        logger.info("Shutdown requested for worker pool")

    def reset(self) -> None:
        """Reset the pool state for a new batch."""
        self._shutdown_requested = False
        self._completed_count = 0

    def set_progress_callback(
        self,
        callback: Callable[[int, int], None] | None,
    ) -> None:
        """Set or clear the progress callback.

        Args:
            callback: Progress callback(completed, total) or None to clear.
        """
        self._progress_callback = callback
