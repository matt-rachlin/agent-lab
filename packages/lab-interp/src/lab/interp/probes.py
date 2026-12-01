"""Linear read-out probes over interp activation caches.

A :class:`LinearProbe` trains a single linear head on the activations at
one hook point (read out at a chosen sequence position) to predict a
label. This is *observational* interpretability: a probe that reads a
feature out of activations is **correlational** evidence — necessary but,
per ADR-054 §2, not sufficient for a causal claim. Pair a probe with an
intervention (:meth:`lab.interp.hooks.ActivationCacheHandle.run_with_intervention`)
to meet the validation bar.

``torch`` is imported lazily inside the methods so ``import
lab.interp.probes`` stays clean on a box without the optional ``interp``
extra (mirroring the lazy TransformerLens import in ``hooks.py``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:  # pragma: no cover - typing-only imports
    import torch  # pyright: ignore[reportMissingImports]
    from lab.interp.hooks import ActivationCacheHandle


@dataclass
class LinearProbe:
    """A linear read-out probe bound to one hook point of a cache handle.

    Construct via :func:`attach_linear_probe`, then :meth:`fit` on labeled
    prompts and :meth:`evaluate`. The input dimension is inferred from the
    first batch of activations at ``fit`` time, so it need not be supplied
    up front.
    """

    handle: ActivationCacheHandle
    hook_point: str
    output_dim: int
    position: int = -1
    _head: Any = field(default=None, repr=False)
    _in_dim: int | None = field(default=None, repr=False)

    def _features(self, prompts: list[str]) -> torch.Tensor:
        """Stack the ``[position]`` activation at ``hook_point`` per prompt.

        Returns a tensor ``[n_prompts, in_dim]``.
        """
        import torch  # pyright: ignore[reportMissingImports]  # optional GPU dep, absent in lean/CI venv

        rows: list[torch.Tensor] = []
        for prompt in prompts:
            activations = self.handle.forward(prompt)
            tensor = activations[self.hook_point]  # [batch, seq, in_dim]
            rows.append(tensor[0, self.position, :])
        return torch.stack(rows)

    def fit(
        self,
        prompts: list[str],
        labels: list[int],
        *,
        epochs: int = 200,
        lr: float = 1e-2,
    ) -> LinearProbe:
        """Train the linear head to predict ``labels`` from the activations.

        Adam on a cross-entropy objective. Returns ``self`` so calls can
        chain. Mutates the probe in place (sets the trained head).
        """
        import torch  # pyright: ignore[reportMissingImports]  # optional GPU dep, absent in lean/CI venv
        from torch import (  # pyright: ignore[reportMissingImports]  # optional GPU dep, absent in lean/CI venv
            nn,
        )

        features = self._features(prompts)
        self._in_dim = int(features.shape[-1])
        targets = torch.tensor(labels, dtype=torch.long)  # pyright: ignore[reportPrivateImportUsage]

        head = nn.Linear(self._in_dim, self.output_dim)
        optimizer = torch.optim.Adam(head.parameters(), lr=lr)
        loss_fn = nn.CrossEntropyLoss()

        head.train()
        for _ in range(epochs):
            optimizer.zero_grad()
            loss = loss_fn(head(features), targets)
            loss.backward()
            optimizer.step()
        head.eval()

        self._head = head
        return self

    def logits(self, prompts: list[str]) -> torch.Tensor:
        """Return the probe's class logits ``[n_prompts, output_dim]``."""
        # Guard before importing torch so an unfit probe raises RuntimeError
        # even in a torch-free env (test_module_and_attach_do_not_require_torch).
        if self._head is None:
            raise RuntimeError("LinearProbe.fit must be called before logits/evaluate")
        import torch  # pyright: ignore[reportMissingImports]  # optional GPU dep, absent in lean/CI venv

        with torch.no_grad():
            return cast("torch.Tensor", self._head(self._features(prompts)))

    def evaluate(self, prompts: list[str], labels: list[int]) -> dict[str, Any]:
        """Accuracy + raw logits + predictions on a labeled prompt set."""
        # logits() applies the unfit-probe guard before touching torch, so an
        # unfit probe raises RuntimeError even without torch installed.
        logits = self.logits(prompts)
        import torch  # pyright: ignore[reportMissingImports]  # optional GPU dep, absent in lean/CI venv

        predictions = logits.argmax(dim=-1)
        targets = torch.tensor(labels, dtype=torch.long)  # pyright: ignore[reportPrivateImportUsage]
        accuracy = float((predictions == targets).float().mean().item())
        return {
            "accuracy": accuracy,
            "logits": logits,
            "predictions": [int(p) for p in predictions.tolist()],
        }


def attach_linear_probe(
    handle: ActivationCacheHandle,
    hook_point: str,
    output_dim: int,
    *,
    position: int = -1,
) -> LinearProbe:
    """Bind a :class:`LinearProbe` to ``hook_point`` on ``handle``.

    The probe is untrained; call :meth:`LinearProbe.fit` with labeled
    prompts before :meth:`LinearProbe.evaluate`. ``position`` selects which
    sequence position's activation is read out (default: the last token).
    """
    return LinearProbe(
        handle=handle,
        hook_point=hook_point,
        output_dim=output_dim,
        position=position,
    )


__all__ = ["LinearProbe", "attach_linear_probe"]
