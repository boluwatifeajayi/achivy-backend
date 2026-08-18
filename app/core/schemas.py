"""Base schema: snake_case in Python, camelCase on the wire.

FastAPI serialises response models by alias, so declaring `avatar_url` here
produces `avatarUrl` in JSON without hand-writing camelCase field names.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class Schema(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
