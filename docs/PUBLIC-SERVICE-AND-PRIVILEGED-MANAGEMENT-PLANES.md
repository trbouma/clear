# Clear’s public service plane and privileged management plane

**Architecture note · Standalone Compose deployment · December 2026**

Clear exposes wallet services to the people who need them while keeping
mint administration inside the operator’s environment. The institution
controls who can enter that environment. Clear checks which requests it
can accept and records the resulting changes in one mint ledger.

[Visitor overview](../website/service-and-management.md) ·
[Deployment configuration](../docker-compose.yaml) ·
[Operational guidance](CLEAR-DEVOPS-RECOMMENDATIONS.md)

## Follow a request

```text
Wallet ────────────────┐
                       ├── HTTPS proxy ── clear:3339 (public) ──────┐
Treasurer ── signed ───┘                                            │
                                                                   ├── one ledger
Approved operator ── controlled host access                         │
                        └── clear-operator container               │
                              clear-root ── loopback:3340 (all) ────┘
```

These are two access paths to one logical mint. The operator container
has broader privileges and must stay out of any public load balancer.
The diagram assumes an operator-provided HTTPS proxy.

| Caller | Interface | Decision |
| --- | --- | --- |
| Wallet | Public discovery, quotes, minting, swaps, proof checks and restoration | Clear validates each operation against the relevant quote, signatures and ledger state. Creating a quote grants no issuance authority. |
| Delegated treasurer | Signed requests to public `/v1/treasury/*` routes | Clear checks the signed action, target mint, freshness, replay protection and applicable grant or CMU authority. A treasurer keeps their private key on their own side. |
| Privileged operator | Local `clear-root` commands and protected `/v1/operator/*` routes | The host controls execution. Clear checks the request source, bearer token and operation-specific rules. |

For example, a wallet requests a quote for 100 credits. An authorized
treasurer can approve that quote remotely using a signed instruction.
The wallet can then collect the approved amount. None of those steps
requires the treasurer to log into the VM or obtain the operator token.
In single-operator mode, the privileged local path can also authorize
issuance. The current operator credential therefore carries monetary power.

## What the standalone deployment enforces

- **Public service.** Compose runs `clear --surface public` on port
  `3339`, published on host loopback by default. The application removes
  operator routes entirely. A request to `/v1/operator/summary` here
  returns 404 even with valid operator credentials. Direct the public
  proxy only to this listener and block operator paths there as well.
- **Management service.** Compose runs `clear-operator` on container
  port `3340` with `--surface all`. It does not publish this port on the
  host. The server listens on container interfaces, so network isolation
  and application checks both matter. Some root workflows need ordinary
  mint routes too. The narrower `--surface operator` excludes those routes.
  The bare server CLI defaults to `all`, so explicitly select `public`
  for every public process.
- **Local execution.** An authorized operator runs
  `docker compose exec clear-operator clear-root info` on the host.
  The CLI connects to `http://127.0.0.1:3340` inside that container and
  rejects non-loopback API URLs. It is a client of the mint API. It
  does not establish a separate financial authority or ledger.
- **Operator requests.** By default an off-loopback request to an
  operator endpoint receives 403 even with a token. An eligible source
  without a valid bearer token receives 401. A deployment that explicitly
  disables `CLEAR_ROOT_API_LOOPBACK_ONLY` uses the configured network
  allowlist instead. That exception does not relax the CLI’s URL check.
  Never forward public traffic to this listener.
- **Treasury requests.** Remote CMU creation and quote authorization
  require the treasury gate to be enabled after verification. Each
  signed route has its own checks. Do not assume disabling issuance
  removes every treasury route or blocks every signed metadata operation.

See the [route filters and access checks](../src/clear/main.py),
[CLI URL checks](../src/clear/root_cli.py), [treasury validation](../src/clear/treasury_auth.py)
and [store transactions](../src/clear/store.py).

## What the institution must protect

Use named access to the VM, strong authentication, restricted administrative
sessions and reviewed elevation. Treat Docker control as privileged host
access. Limit who can read environment files, inspect containers, enter
the operator container, change the proxy, or access storage and backups.
Keep the operator token out of browsers, tickets, shell arguments and logs.

The shared bearer token does not identify the individual who ran a command.
Correlate host access records, approvals and mint audit records. Collect
the actor, time, action and outcome without recording secrets, recovery
material or bearer notes. A host login alone does not constitute a signed
treasurer instruction.

### Isolation limits and hardening priorities

The current split limits HTTP exposure. Both Compose services still receive
the operator token, master secret, service credentials and optional root
secret, and share the data mount containing the root wallet. Both rely on
the same host in the standalone deployment. A compromised public process
could therefore expose sensitive material even though its operator routes
are absent.

Before increasing the number of public servers, inventory which secrets,
files and database permissions each process needs. Remove root wallet
access and unnecessary credentials from public processes, isolate signing
authority where appropriate and test credential rotation and revocation.
These are hardening targets. The existing configuration does not provide
full privilege isolation or independent approval for every monetary action.

## Verification checklist

1. Inspect the effective routes and proxy upstreams. Verify public
   `/v1/info` works and public `/v1/operator/summary` is absent. Never
   transmit a real operator token through the public proxy.
2. Confirm port `3340` has no host publication or public proxy route.
   Verify local operator access from the intended container. A health
   check alone cannot establish operator authorization.
3. In isolated tests, verify wrong-source and missing-token rejection,
   a closed treasury gate for issuance, and rejected replay or
   out-of-scope instructions. Confirm rejected operations leave supply
   unchanged.
4. Repeat these checks after proxy, network, credential or scaling changes.
   Include every public replica and check the operator service separately.

[Access-control tests](../tests/test_clear.py) ·
[CLI tests](../tests/test_root_cli.py) ·
[Mint clustering proposal](CLEAR-MINT-CLUSTERING-AND-HIGH-AVAILABILITY.md)
