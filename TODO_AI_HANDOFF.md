# Agent-Bridge — AI handoff TODO list (2026-12-23)

## Built/tested
- CI green after licence-hygiene and timer-resolution fixes; 2205+ tests pass; shared platform kit.

## Next
- [ ] Finish operational worker isolation adapters (container/MicroVM/sandbox) on a real Linux host.
- [ ] Complete MCP integration/security tests, A2A/AG-UI/A2UI, payment protocol, Universal Bridge hardware integration.
- [ ] Wire MCP/A2A/FIPA/KQML/AgentSpeak/Gobble adapters to policy approvals/audit.
- [ ] Add real device integrations (USB/serial/Bluetooth/MIDI/robotics/IoT) with explicit permission gates; no live actuation by default.
- [ ] Complete cross-repository Genesis integration and native Aetherius bridge.
- [ ] Keep proprietary-brand/legal constraints; validate all external providers licences.
- [ ] Apply estate Decentralised Data Policy (`DECENTRALISED_DATA_POLICY.md`): all persistent app/project data on-chain or Nostr; private data encrypted; no central app DB.
- [ ] Apply estate Governance/Compliance policy (`GOVERNANCE_AND_COMPLIANCE.md`): restricted/standard/unrestricted + KYC/no-KYC modes, consensus gating and hard invariants; legal rule packs/KYC provider pending.
- [ ] Apply estate onboarding/Network ID policy (`ONBOARDING_AND_NETWORK_ID.md`): unique AI permit at username + OS ID + government-ID commitment -> Network ID required only for payments; browser/everyday not required; real KYC/provider, attestation and legal review pending.
