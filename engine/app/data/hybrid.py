from app.data.base import BaseProvider


class HybridProvider(BaseProvider):
    """Real data where it exists, synthetic where it does not."""

    def __init__(self, real: BaseProvider, synthetic: BaseProvider) -> None:
        self.real = real
        self.synthetic = synthetic


def _hybrid(name: str):
    def get(self, *args):
        value = getattr(self.real, name)(*args)
        return value if value is not None else getattr(self.synthetic, name)(*args)

    return get


for _name in [n for n in vars(BaseProvider) if n.startswith("get_")]:
    setattr(HybridProvider, _name, _hybrid(_name))
