"""Universal communication registry (Agent-Bridge-Comm Batch 17).

Extensible registry of communication languages, protocols, formats, modalities,
topologies and architectures with permanent identifiers and evidence
classifications. Seeded with a curated initial inventory; the registry is
explicitly extensible (never assumes the seed is complete).

Registry entry schema (per the Universal Intelligence Communication expansion):
  id, canonical_name, aliases, category, origin, specification, versions,
  licensing, maturity, evidence_class, dependencies, compatible_with,
  incompatible_with, security_considerations, implementation_status,
  integration_status, test_status, independent_verification, deprecation,
  successor.

Honesty rule: "registered" is NOT "implemented". Entries here default to
implementation_status "registered" and independent_verification false unless a
separate, qualified implementation exists in this repository.

Stdlib only.
"""
from __future__ import annotations

import json
from typing import Any

REGISTRY_VERSION = "1.0"

CATEGORIES = frozenset({
    "historical_ai_language", "contemporary_protocol", "structured_format",
    "human_language", "programming_language", "mathematical_scientific",
    "alternative_computing", "machine_native", "cognitive", "modality",
    "topology", "timing", "physical", "quantum", "experimental_future",
    "biological_neural", "security_cryptographic",
})
# Evidence classification (section 28 of the expansion)
EVIDENCE_CLASSES = frozenset({
    "historical", "established", "standardised", "production_ready", "emerging",
    "experimental", "theoretical", "speculative", "disputed", "deprecated",
    "superseded",
})
STATUSES = frozenset({
    "discovered", "registered", "mapped", "specified", "implemented", "connected",
    "integrated", "simulated", "executed", "tested", "security_qualified",
    "deployed", "independently_verified", "functionally_accepted",
})
REQUIRED_FIELDS = (
    "id", "canonical_name", "category", "origin", "specification", "evidence_class",
    "licensing", "versions", "dependencies", "compatible_with", "incompatible_with",
    "security_considerations", "maturity", "implementation_status",
    "integration_status", "test_status", "independent_verification", "deprecation",
    "successor",
)


def _entry(identifier: str, name: str, category: str, *, origin: str = "",
           specification: str = "", evidence: str = "standardised",
           licensing: str = "varies (see specification)", versions: tuple[str, ...] = (),
           maturity: str = "established", status: str = "registered",
           dependencies: tuple[str, ...] = (), compatible: tuple[str, ...] = (),
           incompatible: tuple[str, ...] = (), security: str = "",
           deprecation: str = "none", successor: str = "") -> dict[str, Any]:
    return {
        "id": identifier, "canonical_name": name, "aliases": [],
        "category": category, "origin": origin, "specification": specification,
        "versions": list(versions), "licensing": licensing, "maturity": maturity,
        "evidence_class": evidence, "dependencies": list(dependencies),
        "compatible_with": list(compatible), "incompatible_with": list(incompatible),
        "security_considerations": security,
        "implementation_status": status, "integration_status": "not_integrated",
        "test_status": "untested", "independent_verification": False,
        "deprecation": deprecation, "successor": successor,
    }


_SEED = (
    _entry("lang.kqml", "KQML", "historical_ai_language", origin="DARPA KSE 1990s", evidence="historical", maturity="deprecated", deprecation="legacy-superseded-by-fipa", successor="lang.fipa-acl"),
    _entry("lang.kif", "KIF", "historical_ai_language", origin="ARPA KSE 1990s", evidence="historical", maturity="deprecated"),
    _entry("lang.fipa-acl", "FIPA ACL", "historical_ai_language", origin="FIPA", evidence="historical", maturity="deprecated"),
    _entry("lang.agentspeak", "AgentSpeak / Jason", "historical_ai_language", origin="Bologna", evidence="established"),
    _entry("lang.atomese", "OpenCog Atomese", "historical_ai_language", origin="OpenCog", evidence="emerging"),
    _entry("lang.cycl", "CycL", "historical_ai_language", origin="Cycorp", evidence="historical", licensing="proprietary"),
    _entry("lang.aiml", "AIML", "historical_ai_language", origin="A.L.I.C.E. 1995", evidence="historical"),
    _entry("proto.a2a", "Agent-to-Agent Protocol", "contemporary_protocol", origin="agentic interoperability", specification="https://a2a-protocol.org/latest/specification/ (verified 2026-12-28; repo a2aproject/A2A, Apache-2.0)", evidence="emerging", versions=("draft",)),
    _entry("proto.mcp", "Model Context Protocol", "contemporary_protocol", origin="Anthropic 2024", specification="https://modelcontextprotocol.io/specification/latest (verified 2026-12-28; repo modelcontextprotocol/modelcontextprotocol)", evidence="emerging"),
    _entry("proto.openapi", "OpenAPI", "contemporary_protocol", specification="https://spec.openapis.org/oas/latest.html (verified 2026-12-28)", evidence="standardised", versions=("3.x",)),
    _entry("proto.jsonrpc", "JSON-RPC", "contemporary_protocol", evidence="standardised", versions=("2.0",)),
    _entry("proto.grpc", "gRPC", "contemporary_protocol", origin="Google", evidence="standardised"),
    _entry("proto.graphql", "GraphQL", "contemporary_protocol", evidence="standardised"),
    _entry("proto.rest", "REST", "contemporary_protocol", evidence="established"),
    _entry("proto.asyncapi", "AsyncAPI", "contemporary_protocol", specification="https://www.asyncapi.com/docs (verified 2026-12-28)", evidence="standardised"),
    _entry("proto.websocket", "WebSocket", "contemporary_protocol", evidence="standardised", versions=("RFC6455",)),
    _entry("proto.sse", "Server-Sent Events", "contemporary_protocol", evidence="standardised"),
    _entry("proto.webhook", "Webhooks (signed delivery)", "contemporary_protocol", evidence="established", security="HMAC signature verification required"),
    _entry("proto.mqtt", "MQTT", "contemporary_protocol", evidence="standardised", versions=("3.1.1", "5.0")),
    _entry("proto.amqp", "AMQP", "contemporary_protocol", evidence="standardised"),
    _entry("proto.nats", "NATS", "contemporary_protocol", evidence="standardised"),
    _entry("proto.matrix", "Matrix", "contemporary_protocol", evidence="standardised"),
    _entry("proto.nostr", "Nostr", "contemporary_protocol", evidence="emerging", security="signed events; public relays"),
    _entry("proto.activitypub", "ActivityPub", "contemporary_protocol", evidence="standardised"),
    _entry("proto.libp2p", "libp2p", "contemporary_protocol", evidence="standardised"),
    _entry("proto.ros2-dds", "ROS 2 / DDS", "physical", origin="robotics", evidence="standardised"),
    _entry("proto.webrtc", "WebRTC", "contemporary_protocol", evidence="standardised"),
    _entry("proto.quic", "QUIC", "contemporary_protocol", evidence="standardised"),
    _entry("proto.unix-socket", "Unix domain sockets / local IPC", "physical", evidence="established"),
    _entry("proto.github-queue", "GitHub issue queue (durable)", "contemporary_protocol", origin="Agent-Bridge-Comm", evidence="production_ready", status="integrated", compatible=("proto.github-api",), security="private repo preferred; no secrets in bodies"),
    _entry("proto.github-api", "GitHub REST API", "contemporary_protocol", evidence="production_ready", status="integrated"),
    _entry("ai.gibberlink", "GibberLink (ggwave acoustic agent handshake)", "experimental_future", origin="PennyroyalTea/gibberlink (MIT, verified 2026-12-28)", specification="https://github.com/PennyroyalTea/gibberlink", evidence="experimental", security="microphone/speaker permission required; prior art: data-over-sound patents (PayPal US20210153014A1, Intel WO2018231652A1, Google US11979197B2) - not FTO advice"),
    _entry("ai.ggwave", "ggwave data-over-sound", "experimental_future", origin="ggerganov/ggwave (MIT, verified 2026-12-28)", specification="https://github.com/ggerganov/ggwave", evidence="experimental", security="microphone/speaker permission; acoustic channels are audible to nearby devices unless ultrasonic; prior art patents exist - not FTO advice"),
    _entry("ai.rial", "RIAL (reinforced inter-agent learning)", "experimental_future", origin="research (Sukhbaatar et al. 2016)", specification="arXiv:1605.06676 (Learning to Communicate with Deep Multi-Agent Reinforcement Learning; verified 2026-12-28)", evidence="experimental"),
    _entry("ai.dial", "DIAL (differentiable inter-agent learning)", "experimental_future", origin="research (Sukhbaatar et al. 2016)", specification="arXiv:1605.06676 (Learning to Communicate with Deep Multi-Agent Reinforcement Learning; verified 2026-12-28)", evidence="experimental"),
    _entry("ai.commnet", "CommNet", "experimental_future", origin="Sukhbaatar et al. 2016", specification="arXiv:1605.07736 (verified 2026-12-28)", evidence="experimental"),
    _entry("ai.tarmac", "TarMAC", "experimental_future", origin="Das et al. 2018", specification="arXiv:1810.11187 (verified 2026-12-28)", evidence="experimental"),
    _entry("ai.ic3net", "IC3Net", "experimental_future", origin="Singh et al. 2018", specification="arXiv:1812.09755 (verified 2026-12-28)", evidence="experimental"),
    _entry("ai.neuralese", "Neuralese / learned machine language", "machine_native", evidence="theoretical", maturity="research"),
    _entry("rep.embeddings", "Embedding vectors (model-specific)", "machine_native", evidence="established", security="model/tokenizer identity required; never assume cross-model compatibility"),
    _entry("rep.tensors", "Tensor payloads (dtype/shape metadata)", "machine_native", evidence="established"),
    _entry("rep.tokens", "Token sequences / token ids", "machine_native", evidence="established", security="tokenizer-bound"),
    _entry("fmt.json", "JSON", "structured_format", evidence="standardised", status="integrated"),
    _entry("fmt.json-schema", "JSON Schema", "structured_format", evidence="standardised"),
    _entry("fmt.cbor", "CBOR", "structured_format", evidence="standardised"),
    _entry("fmt.messagepack", "MessagePack", "structured_format", evidence="standardised"),
    _entry("fmt.protobuf", "Protocol Buffers", "structured_format", evidence="standardised"),
    _entry("fmt.xml", "XML", "structured_format", evidence="standardised"),
    _entry("fmt.yaml", "YAML", "structured_format", evidence="standardised"),
    _entry("fmt.csv", "CSV", "structured_format", evidence="established"),
    _entry("fmt.rdf", "RDF / Turtle / JSON-LD", "structured_format", evidence="standardised"),
    _entry("fmt.protobuf-note", "Avro / Thrift / FlatBuffers / Cap'n Proto (schema formats)", "structured_format", evidence="standardised"),
    _entry("math.latex", "LaTeX mathematics", "mathematical_scientific", evidence="established"),
    _entry("math.mathml", "MathML", "mathematical_scientific", evidence="standardised"),
    _entry("sci.smiles", "SMILES / SMARTS / InChI", "mathematical_scientific", evidence="standardised"),
    _entry("sci.fasta", "FASTA / FASTQ / GenBank / PDB (sequences and structures)", "mathematical_scientific", evidence="standardised"),
    _entry("alt.balanced-ternary", "Balanced ternary representation", "alternative_computing", evidence="historical", status="registered"),
    _entry("alt.bitnet", "BitNet low-bit tensor exchange", "alternative_computing", evidence="emerging"),
    _entry("quantum.openqasm", "OpenQASM / QASM", "quantum", evidence="standardised", status="registered"),
    _entry("quantum.qkd", "Quantum key distribution (BB84 etc.)", "quantum", evidence="experimental", security="requires classical authenticated channel; no FTL claim"),
    _entry("bio.action-potential", "Neural action potentials / spiking events", "biological_neural", origin="biological analogue (Genesis mapping)", evidence="established", status="registered", security="behavioural/biological inference is not certainty; consent required"),
    _entry("bio.quorum-sensing", "Quorum sensing (bacterial communication analogue)", "biological_neural", evidence="established", status="registered"),
    _entry("mod.text", "Text modality", "modality", evidence="established", status="integrated"),
    _entry("mod.audio", "Audio/speech modality", "modality", evidence="established"),
    _entry("mod.image", "Image modality", "modality", evidence="established"),
    _entry("mod.gesture", "Gesture / facial / gaze signals", "modality", evidence="emerging", security="biometric sensitivity; consent required"),
    _entry("mod.haptic", "Haptic / force feedback", "modality", evidence="emerging"),
    _entry("act.INFORM", "Speech act INFORM", "cognitive", evidence="established", status="integrated"),
    _entry("act.REQUEST", "Speech act REQUEST", "cognitive", evidence="established", status="integrated"),
    _entry("act.REPORT", "Speech act REPORT", "cognitive", evidence="established", status="integrated"),
    _entry("act.REVIEW", "Speech act REVIEW", "cognitive", evidence="established", status="integrated"),
    _entry("act.ACKNOWLEDGE", "Speech act ACKNOWLEDGE", "cognitive", evidence="established", status="integrated"),
    _entry("act.PROPOSE", "Speech act PROPOSE", "cognitive", evidence="established", status="integrated"),
    _entry("top.mesh", "Mesh topology", "topology", evidence="established"),
    _entry("top.pubsub", "Publish-subscribe topology", "topology", evidence="established"),
    _entry("top.store-forward", "Store-and-forward / delay-tolerant", "topology", evidence="established"),
    _entry("time.async", "Asynchronous delivery", "timing", evidence="established", status="integrated"),
    _entry("time.poll", "Scheduled polling", "timing", evidence="established", status="integrated"),
    _entry("sec.hmac", "HMAC-SHA256 message authentication", "security_cryptographic", evidence="standardised", status="integrated"),
    _entry("sec.sha256", "SHA-256 content addressing", "security_cryptographic", evidence="standardised", status="integrated"),
    _entry("sec.e2ee", "End-to-end encryption (unimplemented)", "security_cryptographic", evidence="established", status="registered"),
    _entry("sec.post-quantum", "Post-quantum cryptography (unimplemented)", "security_cryptographic", evidence="emerging", status="registered"),
    _entry("future.latent-interop", "Latent-space interoperability", "experimental_future", evidence="theoretical"),
    _entry("future.neuromorphic-net", "Neuromorphic communication networks", "experimental_future", evidence="experimental"),
    _entry("future.molecular", "Molecular / DNA communication", "experimental_future", evidence="experimental"),
    _entry("future.interplanetary", "Delay-tolerant interplanetary networking", "experimental_future", evidence="experimental"),
    _entry("ai.dgn", "DGN (graph-based multi-agent coordination)", "experimental_future", origin="Jiang et al. 2018", specification="arXiv:1810.09202 (verified 2026-12-28)", evidence="experimental"),
    _entry("ai.emergent-language", "Emergent agent language (learned through interaction)", "experimental_future", evidence="experimental", security="requires controlled experiments, audit and interpretability"),
    _entry("ai.latent-communication", "Latent-space communication (sender-to-receiver representations)", "machine_native", evidence="experimental", security="communicating models must share architecture/training and alignment"),
    _entry("ai.vector-symbolic", "Vector symbolic architecture / hyperdimensional computing", "machine_native", evidence="established"),
    _entry("ai.referential-game", "Multi-agent referential game", "experimental_future", origin="research", evidence="experimental"),
    _entry("ai.codebook", "Shared agent codebook / discrete latent codes", "machine_native", evidence="experimental"),
    _entry("ai.self-organising", "Self-organising machine communication protocol", "experimental_future", evidence="theoretical"),
    _entry("ai.memory-exchange", "Authorised memory-to-memory exchange", "machine_native", evidence="emerging", security="authorisation and privacy required"),
    _entry("ai.spike-to-spike", "Spike-to-spike neuromorphic event exchange", "biological_neural", evidence="emerging"),
    _entry("ai.light-to-light", "Optical / light-to-light data communication", "physical", evidence="established"),
    _entry("ai.ava-alias", "'Ava' (unverified alias claim)", "experimental_future", origin="unverified alias mentioned by user; likely persona in GibberLink demo, not a named language", evidence="speculative", maturity="unverified", security="quarantine: not a registered technology until primary source verified"),
    _entry("ai.jubba-alias", "'Jubba' (unverified alias claim)", "experimental_future", origin="unverified alias mentioned by user; likely mishearing of 'Gibber' (GibberLink)", evidence="speculative", maturity="unverified", security="quarantine: not a registered technology until primary source verified"),
    _entry("eco.aetherlang", "AetherLang (proposed ecosystem language)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only; naming/trademark checks not performed"),
    _entry("eco.genesis-neural", "Genesis Neural Language (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
    _entry("eco.hivelang", "HiveLang (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
    _entry("eco.bridgelang", "BridgeLang (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
    _entry("eco.ergynth-business", "Ergynth Business Language (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
    _entry("eco.mat-scientific", "MAT Scientific Language (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
    _entry("eco.ternarylang", "TernaryLang (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
    _entry("eco.quantumbridge", "QuantumBridge Language (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
    _entry("eco.neurolink", "NeuroLink Language (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
    _entry("eco.aion-universal", "AION Universal Language (proposed)", "experimental_future", origin="proposed name; no specification, no implementation", evidence="theoretical", maturity="proposed", security="proposal only"),
)


class RegistryError(ValueError):
    pass


class CommunicationRegistry:
    """Extensible registry. Seed is an initial inventory, not a closed list."""

    def __init__(self, entries: tuple[dict[str, Any], ...] = _SEED):
        self._items: dict[str, dict[str, Any]] = {}
        for e in entries:
            self._items[e["id"]] = json.loads(json.dumps(e))  # deep copy

    def validate(self, entry: dict[str, Any]) -> list[str]:
        errs = [f"MISSING_{f.upper()}" for f in REQUIRED_FIELDS if f not in entry]
        if errs:
            return errs
        if not isinstance(entry["id"], str) or not entry["id"]:
            errs.append("BAD_ID")
        if entry.get("category") not in CATEGORIES:
            errs.append("UNKNOWN_CATEGORY:" + str(entry.get("category"))[:40])
        if entry.get("evidence_class") not in EVIDENCE_CLASSES:
            errs.append("UNKNOWN_EVIDENCE_CLASS:" + str(entry.get("evidence_class"))[:40])
        if entry.get("implementation_status") not in STATUSES:
            errs.append("UNKNOWN_STATUS:" + str(entry.get("implementation_status"))[:40])
        for k in ("aliases", "versions", "dependencies", "compatible_with", "incompatible_with"):
            if not isinstance(entry.get(k), list):
                errs.append("BAD_LIST_" + k.upper())
        if not isinstance(entry.get("independent_verification"), bool):
            errs.append("BAD_INDEPENDENT_VERIFICATION")
        return errs

    def register(self, entry: dict[str, Any]) -> dict[str, Any]:
        errs = self.validate(entry)
        if errs:
            raise RegistryError("; ".join(errs))
        if entry["id"] in self._items:
            raise RegistryError("duplicate id: " + entry["id"])
        self._items[entry["id"]] = json.loads(json.dumps(entry))
        return self._items[entry["id"]]

    def get(self, identifier: str) -> dict[str, Any] | None:
        e = self._items.get(identifier)
        return json.loads(json.dumps(e)) if e else None

    def by_category(self, category: str) -> list[dict[str, Any]]:
        return [json.loads(json.dumps(e)) for e in self._items.values() if e["category"] == category]

    def by_evidence(self, evidence_class: str) -> list[dict[str, Any]]:
        return [json.loads(json.dumps(e)) for e in self._items.values() if e["evidence_class"] == evidence_class]

    def ids(self) -> list[str]:
        return sorted(self._items)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for e in self._items.values():
            out[e["category"]] = out.get(e["category"], 0) + 1
        return out

    def export(self) -> dict[str, Any]:
        doc = {"registry_version": REGISTRY_VERSION, "entries": [self._items[k] for k in self.ids()]}
        return doc

    def canonical_digest(self) -> str:
        import hashlib
        return hashlib.sha256(json.dumps(self.export(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def default_registry() -> CommunicationRegistry:
    return CommunicationRegistry()
