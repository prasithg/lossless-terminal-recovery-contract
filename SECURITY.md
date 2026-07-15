# Security policy

## Supported surface

This repository is a conformance fixture, not a production terminal, transport, parser sandbox, or security control. Security fixes are made on the default branch; there are no supported release branches yet.

Report suspected vulnerabilities privately through [GitHub's security advisory form](https://github.com/prasithg/lossless-terminal-recovery-contract/security/advisories/new). Do not include secrets, private terminal transcripts, or customer data in a report or reproduction.

## Trust boundaries

- The CLI reads a caller-selected local JSON file into memory. Use synthetic, trusted fixtures and apply file-size limits before embedding it in a service.
- A passing vector proves only the offset, gap, replacement, high-water, and stale-frame dispositions represented here.
- It does not prove authentication, authorization, WebSocket delivery, PTY isolation, terminal rendering, output-ring consistency, callback synchronization, persistence, reconnect behavior, or process ownership.
- The reference `RecoveryClient` is synchronous and does not provide a lock. Integrations must serialize state transitions around their own callback and replay boundaries.
- The witness contains terminal control text as inert JSON data. Do not write untrusted witness text directly to a real terminal without an appropriate rendering and sanitization policy.
- A missing final frame is not detectable until another frame, attach, probe, or terminal-exit boundary supplies evidence.

No network access, subprocess launch, file write, environment credential read, or terminal mutation occurs in the library or CLI.
