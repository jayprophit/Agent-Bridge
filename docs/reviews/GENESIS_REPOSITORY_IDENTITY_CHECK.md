# Genesis repository identity and component-ownership check (read-only)

**Status: read-only audit performed 2026-12-20; no changes to Genesis or
Genesis-Model repositories. Requires owner decision before integration.**

## 1. Finding: READMEs are byte-identical

- `jayprophit/Genesis/README.md` sha256:
  `ec4224613be4ea486934ebe256845707105d19c88103bb18169dcbec98ab9e5e`
- `jayprophit/Genesis-Model/README.md` sha256:
  `ec4224613be4ea486934ebe256845707105d19c88103bb18169dcbec98ab9e5e`
- Both are 159 lines; `cmp` unavailable in this shell, so identity verified by
  exact sha256 and equal line count. Both files title `# Genesis Model` and
  describe **Genesis-1 / Genesis Model** — the model layer — not the separate
  C++ Genesis organism architecture referenced in Pi-Agent/Aetherius docs.

That means the duplicate README must not be treated as evidence of two
implemented Genesis components. It is a repository-identity/documentation
conflict requiring owner confirmation of which repo owns which component.

## 2. What the shared README claims (Genesis-Model scope)

The README says the repository is the **model layer**, deliberately separate
from:

- `Genesis` — C++ organism: identity, memory, development, authority, tool
  execution;
- `Agent-Bridge` — external tools/devices/browsers/providers (optional);
- `Aetherius-OS` — host/supervisor;
- `IDE-Workspace` — UI.

Implemented component claims in the README (with referenced tests): tokenizer,
decoder/KV cache/vision tower, native tool protocol/schema/approvals, agent loop,
data/training/local presets/resume, local pipeline/chat, checkpoint format,
minimal HTTP runtime, baseline evaluation.

## 3. Critical production-readiness caveat

The README's status table explicitly marks:

- **Trained production checkpoint: Not yet** — needs a local corpus and completed
  run.
- **Real-world vision / speech / native C++ kernels: Not yet** — roadmap phases
  2–4.
- Tiny presets verify gradients/caching/checkpointing but are not useful
  assistants; `local_*` presets are future targets.

Therefore Genesis-Model is **implemented components + baseline tests, not a
production-ready independent model**. The model's independence policy also
forbids fine-tuning/renaming/copying third-party weights/tokenizers and requires
random init, own tokenizer, provenance and named checkpoints.

## 4. Recommended ownership / integration decision

1. **Do not integrate Genesis-Model as a production model for Release B v1.**
   Use an approved existing model provider through the authorized Python
   ProviderGate path for the first working copy.
2. **Resolve repository identity:** confirm `Genesis` is intended to host the C++
   organism architecture and `Genesis-Model` the model layer; correct whichever
   README is wrong (likely `Genesis/README.md` should point to/describe the
   organism or clearly link to Genesis-Model rather than duplicate it verbatim).
   Do not overwrite with assumptions; owner must confirm actual contents/owner.
3. **Keep Genesis Model development separate** until a trained checkpoint,
   model card, dataset provenance, reproducible evaluation and independent
   review exist.
4. **Avoid double-counting:** treat Genesis organism and Genesis-Model as
   separate components with distinct requirement/capability ownership; the
   duplicate README currently provides no evidence of two completed
   implementations.
