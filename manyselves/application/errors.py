class RuntimeStartupError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RuntimeNotReadyError(RuntimeError):
    code = "RUNTIME_NOT_READY"

    def __init__(self) -> None:
        super().__init__("Runtime is not ready")


class RuntimeConsistencyFailedError(RuntimeError):
    code = "RUNTIME_CONSISTENCY_FAILED"

    def __init__(self) -> None:
        super().__init__("Runtime consistency could not be guaranteed")


class CredentialManagedByEnvironmentError(RuntimeError):
    code = "CREDENTIAL_MANAGED_BY_ENVIRONMENT"

    def __init__(self) -> None:
        super().__init__("Provider credential is managed by the environment")


class CommandIdConflictError(RuntimeError):
    code = "COMMAND_ID_CONFLICT"

    def __init__(self) -> None:
        super().__init__("Command ID was already used with different command data")


class RuntimeBusyError(RuntimeError):
    code = "RUNTIME_BUSY"

    def __init__(self, message: str = "Runtime agents must be idle before activating a project") -> None:
        super().__init__(message)


class MaintenanceQuiescedError(RuntimeError):
    code = "MAINTENANCE_QUIESCED"

    def __init__(self) -> None:
        super().__init__("Runtime mutations are disabled during maintenance")


class MaintenanceTokenMismatchError(RuntimeError):
    code = "MAINTENANCE_TOKEN_MISMATCH"

    def __init__(self) -> None:
        super().__init__("Maintenance token does not match the active quiesce")


class AgentNotFoundError(LookupError):
    code = "AGENT_NOT_FOUND"

    def __init__(self, agent_id: str) -> None:
        super().__init__(f"Agent was not found: {agent_id}")


class CheckpointNotFoundError(LookupError):
    code = "CHECKPOINT_NOT_FOUND"

    def __init__(self, checkpoint_id: str) -> None:
        super().__init__(f"Checkpoint was not found: {checkpoint_id}")


class RollbackPreflightUnsupportedError(RuntimeError):
    code = "ROLLBACK_PREFLIGHT_UNSUPPORTED"

    def __init__(self) -> None:
        super().__init__("Rollback preflight is unsupported by the active runtime")
