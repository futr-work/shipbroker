# Shipmates and stations

A buyer should be able to answer three questions before commissioning a Ship. Who owns the work? What may they do without asking? What evidence will I receive?

Describe the crew in the mission brief or package README. For each station, name the expected result, the allowed actions, the next recipient and the condition that stops work. One person can cover several stations. Keep independent review separate from production.

## Map the crew to the v1 contract

| Decision | Where it belongs |
|---|---|
| Who can direct the mission? | The operator delegates command. `bridge.captain_role` names the role. Describe the limits of that delegation in the brief. |
| What starts work or needs a decision? | Declare triggers, approval gates and the kill switch in `bridge`. Verify that the target Harbor enforces the policy before granting access. |
| Which work needs a model? | Name capabilities in `engine_room.roles`. Choose a tier and mark untrusted inputs. The buyer supplies the model bindings. |
| What can a station use? | Declare skills, MCP servers and secret slots in `rigging`. Scope actual credentials at deployment. |
| What keeps review independent? | Pair `rudder.require_cross_family_audit` with an auditor’s `different_family_from` and test the bindings. |
| What travels with the Ship? | Document inputs and outputs in `cargo`, memory boundaries in `logbook` and offline checks in `sea_trials`. Keep customer records in their Harbor. |

A department name does not create a process. The [v1 schema](../spec/schemas/ship.v1.schema.json) has no field for a reporting hierarchy. Use the brief for titles and reporting lines. Implement handoffs in the workload or a [Shipyard Formula](https://github.com/futr-work/shipyard#pluggable-crew--advisor).

The [Creative Catamaran manifest](../examples/creative-catamaran-content/ship.yaml) shows why the distinction matters. Its researcher handles untrusted input and its copywriter drafts. The brand auditor declares `different_family_from: "copywriter"`, while `rudder.require_cross_family_audit` is false. A buyer who needs independent review should require it in policy and test that the Harbor rejects a same-family pairing. The manifest also reserves social publishing for human approval.

## Proposed SEO/AGO crew

In this proposed charter, SEO covers search engine optimization and AGO covers visibility in AI-generated answers. This example grants no access to customer systems.

The owner appoints a Harbor operator and sets the business goal, spend limit and publication policy. The Captain chooses priorities within that mandate. The First Officer coordinates the work and returns exceptions to the Captain. Each department lead is accountable for a specific handoff.

| Station | Responsibility | Handoff |
|---|---|---|
| Navigator | Find a search opportunity and check whether the evidence is strong enough | Query, landing page, date range and baseline to the First Officer |
| Surveyor | Check local service coverage and directory listings | Verified facts and unresolved claims to the editor |
| Chief Engineer | Diagnose indexing, canonical or internal linking problems | Reproducible finding and a reversible change to the Inspector |
| Editor | Coordinate research, writing and original imagery | Sourced draft and change summary to the Inspector |
| Communications Officer | Check how AI answers cite the business | Dated prompts, cited URLs and missing evidence to the Navigator |
| Inspector | Independently check the exact revision against the Order | Acceptance or revision request with evidence to the Captain |
| Purser | Compare operating cost with qualified leads and attributed value | Outcome, cost and attribution limits to the owner |

### A voyage a buyer can test

Suppose a directory lists a business in the wrong city. The Surveyor checks the source and flags any conflict. The First Officer scopes an Order to one listing. The Editor prepares a correction. The Inspector verifies the revision and source. Under a human publication gate, the Ship stops there until the operator approves that revision.

After release, verify the public URL and record the revision and check in the Logbook. The Purser can report referral changes once comparable data exists. A successful publication proves the correction went live. Revenue impact remains unknown until measured.

## Before offering a charter

- Classify the package and run offline Sea Trials with synthetic data. Include a conflicting address, missing evidence and a rejected revision.
- Commission in a clean Harbor with buyer-selected models. Check that missing credentials and denied approvals prevent the relevant actions.
- Test the kill switch, cost limits and rollback in a controlled deployment. Confirm that a changed revision requires fresh review.
- Show the buyer a redacted receipt and the cost of one voyage. Distinguish the charter price from model, hosting and provider costs.
