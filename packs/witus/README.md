# WitUS pack

Models of the WitUS apps' own AI workflows, starting with the support inbox triage flow (template 5). Each
template here follows how the real code behaves, with file references in its comments.

Rules for this pack:
- **No real user data.** Scenarios are invented to match the code's behavior. Never paste a real submission,
  name, email, or message. The repo is public.
- **Simulated results only**, the same as every pack. Numbers come from ASSUMPTIONS.md.
- **No company or product names** other than the WitUS apps themselves.

## Templates

- `witus-inbox-triage` (template 5): the support inbox triage flow, modeled on the WitUS triage agent.
  Receive a submission, one AI step (classify), read-only lookups, propose an action in plain code, two rule steps,
  a person approves, then execute, check the receipt, and mark the run done. Scenarios W1 to W7. Each scenario
  file names the real code it models, with file and line, and its summary says where the real code differs
  from the lab.
