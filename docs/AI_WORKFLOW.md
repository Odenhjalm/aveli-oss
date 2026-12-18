# How I work with AI coding agents

*An engineering note by Odenhjalm, December 2026*

Hundreds of tests had passed on an email delivery change. One question still mattered. **What if the provider accepted the message and our worker stopped before saving the receipt?**

A separate investigation showed how a retry could deliver a second copy. That changed my acceptance criteria. I wanted to see what the worker knew at the point of failure, what it could safely repeat and when it had to leave the outcome unresolved.

## Why I built Aveli OS

I use AI coding agents every day to develop and maintain Aveli. By my estimate, about 1,300 people actively used the live application in December 2026. The [public source preview](HISTORY.md) lets other engineers study individual decisions without access to the live service.

As work stretched across sessions and models, I found that each new agent could read the code but miss why an earlier decision mattered. I developed Aveli OS to carry those decisions forward. It gives the next person or agent the problem, the constraints, the evidence and the questions that are still open.

I own the product direction, architectural decisions and final acceptance. I use agents to investigate, implement, test and challenge changes. The [public Aveli OS guide](../aveli_os/AVELI_OPERATING_SYSTEM.md) describes the roles and includes a worked example. It covers part of my development process. It carries no authority to operate the live service.

## What happens during a change

1. **Start from an observation.** I describe a user problem or product idea. Before editing code, I ask an agent to trace the current behavior, identify dependencies and find assumptions that disagree across components.
2. **Choose the behavior to protect.** I review the competing explanations and decide what the user should experience. I record why I chose that approach, what may change and a case that should fail.
3. **Order the work.** For larger projects I use a directed acyclic graph of [task cards](../aveli_os/tasks/RUN_DETERMINISTIC_DAG.md). Each card names the responsible role, prerequisites, permitted changes and measurable acceptance criteria. If the supporting evidence changes, [the same approved plan can fail validation](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/tools/verification/tests/test_plan_feasibility.py#L305-L316).
4. **Try to disprove the result.** I ask one agent to implement the change and run tests. I often give a separate agent the original problem and ask it to find a counterexample. I inspect the diff, the failed attempts and the regression results. A second agent can share the first agent's blind spots, especially when both use the same test setup.
5. **Check the experience myself.** I test the user journey manually and decide whether the result needs refinement or a different design. For the live product, I follow accepted changes through Git, integration, deployment and post-deployment checks. I update the workflow when a missed case reveals a gap.

## Which operation is safe to repeat?

The email example is a retrospective from development. It describes a failure mode we investigated. It does not establish that a recipient received a duplicate in production.

| What the worker knows | What I ask the reviewer to check |
| --- | --- |
| The provider returned an outcome, but saving it failed. | Can the worker retry the database write using the same evidence without calling the provider again? |
| The request timed out. | Does the caller preserve uncertainty, or does it assume rejection and send again? |
| The worker stopped before it could record the outcome. | What durable evidence survives a restart? Who can reconcile the original attempt before another send? |

The public code illustrates the first two questions. In [the notification dispatcher](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/backend/app/services/notification_email_dispatch_service.py#L230-L300), `_record` retries the local write. The provider call lives outside that loop. A [mock transport test](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/backend/tests/test_frozen_notification_email.py#L146-L166) expects one request and an uncertain result on a read timeout or connection error.

The third question needs a different experiment. A reviewer would need to stop a worker after a simulated provider accepts the request, restart it against persistent state and count what reaches the provider. The linked timeout test leaves that question open.

## Try the same review on a teacher's edit

A teacher edits an offer while a generation job is running. The draft returns later. Should it replace the teacher's work?

Open the [changed revision case](https://odenhjalm.github.io/aveli-oss/#campaign/revision). Predict the result, then compare the [snapshot check](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/backend/app/services/teacher_offer_campaign_generation_worker.py#L643-L660) with the [five lab inputs](https://github.com/Odenhjalm/aveli-oss/blob/c43f56bc7fb7995058a897c26b9e2aa11b6e8cdc/examples/review_lab.py#L399-L421). The original snapshot matches. Changing the revision, authorship, content hash or intended replacement makes the check fail.

I would ask for one more observation before accepting a guarantee about concurrent edits. Save a manual change while the job is in flight, let the job finish and read back the teacher's text. The lab tests the comparison in isolation. That last check would test what the teacher actually sees.
