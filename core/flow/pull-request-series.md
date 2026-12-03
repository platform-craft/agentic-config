## Pull request series

Merge often, in small pull requests. A feature larger than one reviewable change ships as an ordered series of pull requests, each published when ready.

- **The architect recommends the series**: each pull request with the user-facing capability it enables, its files, and an estimate. A pull request that cannot name one probably should not exist. The split follows what reviews and merges cleanly, not the order of `tasks.md`. The principal confirms it at the scope gate and the user approves it with the frozen brief.
- **No added scope**: the series only divides the approved work.
- **Small and standalone**: each pull request passes the profile's checks and reviews without the ones after it. Aim for 500 to 700 changed lines including tests.
- **One per platform** when the same capability is built per operating system or platform, after the shared groundwork.
- **Publish as you go**: open each pull request as a draft and push each finished pull request (see **Publication**). Never hold more than one pull request's work unpublished. Mark each one ready once it passes its gates, before you start the next. Stack the next branch on the previous one until it merges. Work without a series still publishes at each natural boundary. Small published steps keep review and merge quick.
- **Keep series short**: a series counts toward its task's size cap (see **Brief and growth limit**). Approving the series' estimates names a larger size. Much longer than five pull requests means the feature should be split. Return to the user. A long series is hard to review.
