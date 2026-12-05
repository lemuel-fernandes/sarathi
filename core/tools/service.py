from typing import Any

from core.pack_loader import Pack
from core.tools.config import ToolConfig, ToolSpec, load_tool_config
from core.tools.data import PackDataStore, ToolDataError


class ToolExecutionError(Exception):
    pass


class ApprovalRequiredError(ToolExecutionError):
    pass


class ToolService:
    def __init__(self, store: PackDataStore) -> None:
        self._store = store
        self._configs: dict[str, ToolConfig] = {}

    def config(self, pack: Pack) -> ToolConfig:
        if pack.name not in self._configs:
            self._configs[pack.name] = load_tool_config(pack)
        return self._configs[pack.name]

    def execute(self, pack: Pack, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        spec = self._spec(pack, tool)
        if not spec.read_only:
            raise ApprovalRequiredError(f"tool '{tool}' requires approval")
        return self._read(pack.name, spec, args)

    def execute_approved(self, pack: Pack, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        spec = self._spec(pack, tool)
        if not spec.requires_approval:
            raise ToolExecutionError(f"tool '{tool}' does not require approval")
        device_id = self._string_arg(args, "device_id")
        self._reject_extra(args, {"device_id"})
        try:
            return self._store.freeze_device(pack.name, device_id)
        except ToolDataError as exc:
            raise ToolExecutionError(str(exc)) from exc

    def _read(self, pack: str, spec: ToolSpec, args: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._read_handler(pack, spec, args)
        except ToolDataError as exc:
            raise ToolExecutionError(str(exc)) from exc

    def _read_handler(self, pack: str, spec: ToolSpec, args: dict[str, Any]) -> dict[str, Any]:
        if spec.name == "get_transaction":
            transaction_id = self._string_arg(args, "transaction_id")
            self._reject_extra(args, {"transaction_id"})
            return self._store.get_transaction(pack, transaction_id)
        if spec.name == "list_merchant_transactions":
            merchant_id = self._string_arg(args, "merchant_id")
            limit = self._limit_arg(args)
            self._reject_extra(args, {"merchant_id", "limit"})
            return self._store.list_merchant_transactions(pack, merchant_id, limit)
        if spec.name == "list_device_events":
            device_id = self._string_arg(args, "device_id")
            limit = self._limit_arg(args)
            self._reject_extra(args, {"device_id", "limit"})
            return self._store.list_device_events(pack, device_id, limit)
        raise ToolExecutionError(f"tool '{spec.name}' has no handler")

    def _spec(self, pack: Pack, name: str) -> ToolSpec:
        spec = self.config(pack).get(name)
        if spec is None:
            raise ToolExecutionError(f"unknown tool '{name}'")
        return spec

    @staticmethod
    def _string_arg(args: dict[str, Any], name: str) -> str:
        value = args.get(name)
        if not isinstance(value, str) or not value:
            raise ToolExecutionError(f"tool argument '{name}' must be a non-empty string")
        return value

    @staticmethod
    def _limit_arg(args: dict[str, Any]) -> int:
        value = args.get("limit", 10)
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 100:
            raise ToolExecutionError("tool argument 'limit' must be between 1 and 100")
        return value

    @staticmethod
    def _reject_extra(args: dict[str, Any], allowed: set[str]) -> None:
        extra = set(args) - allowed
        if extra:
            raise ToolExecutionError(f"unexpected tool arguments: {', '.join(sorted(extra))}")
