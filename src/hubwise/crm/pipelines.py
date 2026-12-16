"""Pipelines and their stages."""

from collections.abc import Iterable, Sequence
from typing import Unpack

from hubwise._core.operation import Operation, Request, decoder, discard, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Page
from hubwise.models.base import ObjectType, type_name
from hubwise.models.schema import Pipeline, PipelineChanges, PipelineStage, StageChanges, changes_to_wire

__all__ = ["AsyncPipelines", "Pipelines"]

_decode_pipeline = decoder(Pipeline)
_decode_pipelines = decoder(Page[Pipeline])
_decode_stage = decoder(PipelineStage)


class PipelineOperations:
    """Builds pipeline operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._path = f"/crm/pipelines/{api_version}"

    def list(self, object_type: ObjectType) -> Operation[Sequence[Pipeline]]:
        request = Request(method="GET", path=self._pipelines(object_type))
        return Operation(request, lambda content: _decode_pipelines(content).results)

    def get(self, object_type: ObjectType, id: str) -> Operation[Pipeline]:
        return Operation(Request(method="GET", path=self._pipeline(object_type, id)), _decode_pipeline)

    def create(
        self, object_type: ObjectType, label: str, stages: Iterable[PipelineStage], id: str | None, display_order: int
    ) -> Operation[Pipeline]:
        body = {
            "label": label,
            "displayOrder": display_order,
            "stages": [stage.to_wire(position) for position, stage in enumerate(stages)],
        }
        if id is not None:
            body["pipelineId"] = id
        return Operation(Request(method="POST", path=self._pipelines(object_type), json=body), _decode_pipeline)

    def update(self, object_type: ObjectType, id: str, changes: PipelineChanges) -> Operation[Pipeline]:
        request = Request(method="PATCH", path=self._pipeline(object_type, id), json=changes_to_wire(changes))
        return Operation(request, _decode_pipeline)

    def archive(self, object_type: ObjectType, id: str, force: bool) -> Operation[None]:
        request = Request(method="DELETE", path=self._pipeline(object_type, id), params=_usage_check(force))
        return Operation(request, discard)

    def create_stage(self, object_type: ObjectType, pipeline_id: str, stage: PipelineStage) -> Operation[PipelineStage]:
        path = f"{self._pipeline(object_type, pipeline_id)}/stages"
        return Operation(Request(method="POST", path=path, json=stage.to_wire()), _decode_stage)

    def update_stage(
        self, object_type: ObjectType, pipeline_id: str, stage_id: str, changes: StageChanges
    ) -> Operation[PipelineStage]:
        path = self._stage(object_type, pipeline_id, stage_id)
        return Operation(Request(method="PATCH", path=path, json=changes_to_wire(changes)), _decode_stage)

    def archive_stage(self, object_type: ObjectType, pipeline_id: str, stage_id: str, force: bool) -> Operation[None]:
        path = self._stage(object_type, pipeline_id, stage_id)
        return Operation(Request(method="DELETE", path=path, params=_usage_check(force)), discard)

    def _pipelines(self, object_type: ObjectType) -> str:
        return f"{self._path}/{segment(type_name(object_type))}"

    def _pipeline(self, object_type: ObjectType, id: str) -> str:
        return f"{self._pipelines(object_type)}/{segment(id)}"

    def _stage(self, object_type: ObjectType, pipeline_id: str, stage_id: str) -> str:
        return f"{self._pipeline(object_type, pipeline_id)}/stages/{segment(stage_id)}"


def _usage_check(force: bool) -> dict[str, str]:
    """Deals have their own parameter. Both are always sent, as older API versions may not check by default."""
    check = str(not force).lower()
    return {"validateReferencesBeforeDelete": check, "validateDealStageUsagesBeforeDelete": check}


class Pipelines:
    """Pipelines of any object type. Get it from :attr:`hubwise.Client.pipelines`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = PipelineOperations(api_version)

    def list(self, object_type: ObjectType) -> Sequence[Pipeline]:
        """List the pipelines of an object type, with their stages."""
        return self._transport.execute(self._ops.list(object_type))

    def get(self, object_type: ObjectType, id: str) -> Pipeline:
        """Fetch a pipeline and its stages."""
        return self._transport.execute(self._ops.get(object_type, id))

    def create(
        self,
        object_type: ObjectType,
        *,
        label: str,
        stages: Iterable[PipelineStage],
        id: str | None = None,
        display_order: int = 0,
    ) -> Pipeline:
        """Create a pipeline. Stages keep the order they are given in."""
        return self._transport.execute(self._ops.create(object_type, label, stages, id, display_order))

    def update(self, object_type: ObjectType, id: str, **changes: Unpack[PipelineChanges]) -> Pipeline:
        """Change the given fields of a pipeline. Stages are left as they are."""
        return self._transport.execute(self._ops.update(object_type, id, changes))

    def archive(self, object_type: ObjectType, id: str, *, force: bool = False) -> None:
        """Delete a pipeline. HubSpot refuses if records still use it, unless ``force`` is set.

        HubSpot may not notice records that started using it a few seconds ago.
        """
        self._transport.execute(self._ops.archive(object_type, id, force))

    def create_stage(self, object_type: ObjectType, pipeline_id: str, stage: PipelineStage) -> PipelineStage:
        """Add a stage to a pipeline, at the place given by its ``display_order``."""
        return self._transport.execute(self._ops.create_stage(object_type, pipeline_id, stage))

    def update_stage(
        self, object_type: ObjectType, pipeline_id: str, stage_id: str, **changes: Unpack[StageChanges]
    ) -> PipelineStage:
        """Change the given fields of a stage. HubSpot always requires ``metadata``."""
        return self._transport.execute(self._ops.update_stage(object_type, pipeline_id, stage_id, changes))

    def archive_stage(self, object_type: ObjectType, pipeline_id: str, stage_id: str, *, force: bool = False) -> None:
        """Delete a stage. HubSpot refuses if records are still in it, unless ``force`` is set.

        HubSpot may not notice records that entered it a few seconds ago.
        """
        self._transport.execute(self._ops.archive_stage(object_type, pipeline_id, stage_id, force))


class AsyncPipelines:
    """Pipelines of any object type. Get it from :attr:`hubwise.AsyncClient.pipelines`."""

    def __init__(self, transport: AsyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = PipelineOperations(api_version)

    async def list(self, object_type: ObjectType) -> Sequence[Pipeline]:
        """List the pipelines of an object type, with their stages."""
        return await self._transport.execute(self._ops.list(object_type))

    async def get(self, object_type: ObjectType, id: str) -> Pipeline:
        """Fetch a pipeline and its stages."""
        return await self._transport.execute(self._ops.get(object_type, id))

    async def create(
        self,
        object_type: ObjectType,
        *,
        label: str,
        stages: Iterable[PipelineStage],
        id: str | None = None,
        display_order: int = 0,
    ) -> Pipeline:
        """Create a pipeline. Stages keep the order they are given in."""
        return await self._transport.execute(self._ops.create(object_type, label, stages, id, display_order))

    async def update(self, object_type: ObjectType, id: str, **changes: Unpack[PipelineChanges]) -> Pipeline:
        """Change the given fields of a pipeline. Stages are left as they are."""
        return await self._transport.execute(self._ops.update(object_type, id, changes))

    async def archive(self, object_type: ObjectType, id: str, *, force: bool = False) -> None:
        """Delete a pipeline. HubSpot refuses if records still use it, unless ``force`` is set.

        HubSpot may not notice records that started using it a few seconds ago.
        """
        await self._transport.execute(self._ops.archive(object_type, id, force))

    async def create_stage(self, object_type: ObjectType, pipeline_id: str, stage: PipelineStage) -> PipelineStage:
        """Add a stage to a pipeline, at the place given by its ``display_order``."""
        return await self._transport.execute(self._ops.create_stage(object_type, pipeline_id, stage))

    async def update_stage(
        self, object_type: ObjectType, pipeline_id: str, stage_id: str, **changes: Unpack[StageChanges]
    ) -> PipelineStage:
        """Change the given fields of a stage. HubSpot always requires ``metadata``."""
        return await self._transport.execute(self._ops.update_stage(object_type, pipeline_id, stage_id, changes))

    async def archive_stage(
        self, object_type: ObjectType, pipeline_id: str, stage_id: str, *, force: bool = False
    ) -> None:
        """Delete a stage. HubSpot refuses if records are still in it, unless ``force`` is set.

        HubSpot may not notice records that entered it a few seconds ago.
        """
        await self._transport.execute(self._ops.archive_stage(object_type, pipeline_id, stage_id, force))
