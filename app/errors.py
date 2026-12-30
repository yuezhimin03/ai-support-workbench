"""Typed application errors mapped to HTTP status codes by the server layer."""


class AppError(Exception):
    status = 400
    code = "bad_request"


class ValidationError(AppError):
    status = 400
    code = "validation_error"


class UnauthorizedError(AppError):
    status = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    status = 403
    code = "forbidden"


class NotFoundError(AppError):
    status = 404
    code = "not_found"


class InvalidTransitionError(AppError):
    status = 409
    code = "invalid_transition"
