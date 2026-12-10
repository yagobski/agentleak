# Publish AgentLeak findings in code review

Run AgentLeak where you already test the agent. The CI publisher takes an
AgentLeak SARIF 2.1.0 report and exports the policy result, finding counts
and relative file and line coordinates. Annotations and Code Quality reports
use a fixed message with the AgentRisk level and a known trace channel when
present. They omit SARIF messages, snippets, values, free-form identifiers and
trace content. Keep original artifacts in your own restricted CI storage.

The publisher is a dependency-free Python 3.10+ script in
[`scripts/publish_findings.py`](../scripts/publish_findings.py). Fetch it from
a reviewed AgentLeak commit and pin that SHA in CI. Use the same
`--minimum` value in the gate and the publisher. The publisher succeeds when
delivery succeeds, including when it delivers a blocked verdict.

## GitHub App

1. Create a GitHub App with repository permission **Checks: Read and write**.
   Disable webhooks and install the app on the repositories you select.
2. Save its **App ID** as `AGENTLEAK_APP_ID` in Actions variables. Save its
   private key as `AGENTLEAK_APP_PRIVATE_KEY` in the trusted publishing
   environment. Generate a short-lived installation token there with
   [actions/create-github-app-token](https://github.com/actions/create-github-app-token).
3. Pin the publisher and set `REVIEWED_SHA` to the exact commit analyzed,
   normally the PR head SHA. Publish from a trusted job that receives only
   the SARIF artifact and verified source metadata. The app token requires
   installation on the repository receiving the check.

```bash
python publish_findings.py github agentleak.sarif \
  --repository "$GITHUB_REPOSITORY" --sha "$REVIEWED_SHA" \
  --app-id "$AGENTLEAK_APP_ID" --minimum 80
```

The script uses the installation token in `AGENTLEAK_GITHUB_TOKEN`. It creates
the **AgentLeak privacy** check run with up to 50 distinct annotations and
skips an identical repeat from the same app and commit. Select the app as the
expected status source in your repository ruleset after the first successful
delivery. Use the existing [GitHub Action](ci-gate.md#sarif-and-pull-request-comments)
as the CI gate for fork pull requests. Keep installation credentials out of jobs
that run code supplied by a pull request, and avoid `pull_request_target`
workflows that check out and execute PR code.

## GitLab

1. Generate a GitLab Code Quality artifact in the scan job. Use the same
   report on the target branch so GitLab can show newly introduced findings.
   This works without a write token.

   ```bash
   python publish_findings.py gitlab-code-quality agentleak.sarif --output gl-code-quality-report.json
   ```

   ```yaml
   artifacts:
     when: always
     reports:
       codequality: gl-code-quality-report.json
   ```

2. For the optional commit status and merge request summary, create a
   project access token with the `api` scope and Developer role, and store
   it in `AGENTLEAK_GITLAB_TOKEN` as a masked, protected CI variable. Run
   the publisher only from trusted pipelines. Pass the detached merge
   request pipeline's head SHA, project and IID. For a branch pipeline,
   omit the merge request argument.

   ```bash
   python publish_findings.py gitlab agentleak.sarif \
     --project-id "$CI_PROJECT_ID" --sha "$CI_COMMIT_SHA" \
     --pipeline-id "$CI_PIPELINE_ID" --merge-request "$CI_MERGE_REQUEST_IID" --minimum 80
   ```

   The publisher verifies that the same-project merge request still points
   to that commit, posts the commit status and updates its own merge request
   note. It uses `CI_API_V4_URL` for GitLab Self-Managed. Keep the actual
   blocking gate in the pipeline and enable **Pipelines must succeed** in
   project settings.

GitHub installations and GitLab project access are configured by repository
owners. The scanner and its project policy run in their existing CI.
