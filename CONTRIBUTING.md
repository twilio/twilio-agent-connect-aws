# Contributing to `twilio-agent-connect-aws`

We'd love for you to contribute to our source code and to make `twilio-agent-connect-aws` even better than it is today! Here are the guidelines we'd like you to follow:

- [Code of Conduct](#code-of-conduct)
- [Question or Problem?](#got-an-apiproduct-question-or-problem)
- [Issues and Bugs](#found-an-issue)
- [Feature Requests](#want-a-feature)
- [Documentation Fixes](#want-a-doc-fix)
- [Submission Guidelines](#submission-guidelines)
- [Coding Rules](#coding-rules)
- [Security](#security)

## Code of Conduct

Help us keep this project open and inclusive. Please be kind and considerate of other developers, and treat all community members with respect.

## Got an API/Product Question or Problem?

If you have questions about how to use the SDK, please check out the [README](README.md) and [Getting Started guide](getting_started/README.md) first.

If you still need help, reach out to [Twilio Support](https://www.twilio.com/help/contact). GitHub issues are reserved for bug reports and feature requests, not general support questions.

## Found an Issue?

If you find a bug in the source code or a mistake in the documentation, you can help us by submitting an issue to our [GitHub Repository][github]. Even better, you can submit a Pull Request with a fix.

## Want a Feature?

You can request a new feature by submitting an issue to our [GitHub Repository][github].

If you would like to implement a new feature then consider what kind of change it is:

- **Major Changes** should be discussed first in an issue so that we can coordinate efforts, prevent duplication of work, and help you craft the change so that it is successfully accepted into the project.
- **Small Changes** can be crafted and submitted to the [GitHub Repository][github] as a Pull Request.

## Want a Doc Fix?

If you want to help improve the docs, create an issue or submit a Pull Request with your proposed changes.

## Submission Guidelines

### Submitting an Issue

Before you submit your issue, search the archive — maybe your question was already answered.

If your issue appears to be a bug, and hasn't been reported, open a new issue. Help us maximize the effort we can spend fixing issues and adding new features by not reporting duplicate issues. Providing the following information will increase the chances of your issue being dealt with quickly:

- **Overview of the Issue** - if an error is being thrown, include the stack trace
- **Motivation / Use Case** - explain why this is a bug for you
- **SDK Version** - which version of the SDK are you using?
- **Python Version** - which version of Python are you running? (must be 3.10+)
- **Operating System** - if relevant
- **Reproduce the Error** - provide steps or an isolated code snippet that reproduces the issue
- **Related Issues** - has a similar issue been reported before?
- **Suggest a Fix** - if you can't fix the bug yourself, perhaps you can point to what might be causing the problem

### Submitting a Pull Request

Before you submit your Pull Request (PR) consider the following:

1. Search [GitHub](https://github.com/twilio/twilio-agent-connect-aws/pulls) for an open or closed PR that relates to your submission. You don't want to duplicate effort.

2. Fork the repo and create a new branch from `main`:

   ```shell
   git checkout -b my-fix-branch main
   ```

3. Set up your development environment:

   ```shell
   make dev-setup
   ```

4. Make your changes, **including appropriate test cases**.

5. Follow our [Coding Rules](#coding-rules).

6. Run the full validation suite and ensure all checks pass:

   ```shell
   make check
   ```

7. Commit your changes with a descriptive commit message.

8. Push your branch to GitHub:

   ```shell
   git push origin my-fix-branch
   ```

9. Open a Pull Request against `main`.

After your pull request is merged, you can safely delete your branch and pull the changes from the main (upstream) repository.

## Coding Rules

To ensure consistency throughout the source code, keep these rules in mind as you are working:

- **Tests** - All features or bug fixes must be tested. Write tests using [pytest](https://docs.pytest.org/).
- **Type Safety** - Code must pass `make type-check` (mypy with the project's configured strictness settings).
- **Linting** - Code must pass `make lint` (ruff).
- **Formatting** - Code must pass `make format` (ruff format — line length 100). Run `make format` to auto-fix.
- **Python Version** - Target Python 3.10+. Use modern syntax (type unions with `|`, etc.).

## SDK Compatibility Checks

`make check` runs against the `twilio-agent-connect` version in `uv.lock`. CI runs the same `make lint`, `make type-check` and `make test` targets against that version, and again, as the `TAC Compat - <version>` jobs, against the latest patch of every SDK minor allowed by the `twilio-agent-connect` range in `pyproject.toml`.

If one of those jobs fails, its job summary shows the commands to reproduce it locally. Then either:

1. Keep supporting that version: avoid or guard the SDK API that is missing or different there.
2. Drop it on purpose: raise the lower bound of every `twilio-agent-connect` requirement in `pyproject.toml` and run `uv lock`. The matrix follows the new range automatically.

## Security

### Secure Coding Practice

Contributions follow the [OWASP Secure Coding Practices Quick Reference Guide](https://owasp.org/www-project-secure-coding-practices-quick-reference-guide/), plus these project rules:

- **Validate inbound Twilio requests** - `AgentCoreLambdaProxy` (`src/tac_aws/proxy/agentcore_lambda.py`) checks the `X-Twilio-Signature` of every request with `TwilioSignatureValidator` (`src/tac_aws/proxy/validation.py`), against the configured Auth Token, before it routes to `/twiml` or `/webhook`, and answers a missing or invalid signature with a 403. The signature is checked against `https://<Host><rawPath>?<rawQueryString>`, with a form body checked as signed parameters and any other body against the signed `bodySHA256` query parameter; a non-form body without `bodySHA256` is rejected. `TACAgentCoreApp` (`src/tac_aws/server/agentcore_app.py`) does not check Twilio signatures: it relies on AgentCore's AWS authentication, so its HTTP entrypoint is reached through `invoke_agent_runtime` calls signed with AWS credentials, and its voice WebSocket through the presigned URL (valid for 300 seconds) that the proxy issues for a validated TwiML request. Keep the proxy in front of it. `TACAWSFastAPIServer` (`src/tac_aws/server/fastapi_server.py`) extends the core SDK's `TACFastAPIServer`, which checks the signature of its webhook routes and of the voice WebSocket handshake; its `ALBForwardedHeadersMiddleware` only sets `X-Forwarded-Host` (when missing) and `X-Forwarded-Proto` from `TACConfig.voice_public_domain`, so the URL it checks matches the one Twilio signed. The Strands, Bedrock and AgentCore connectors add no routes. Protect any new inbound route the same way: with `TwilioSignatureValidator`, or with `build_http_signature_dependency` or `build_websocket_signature_dependency` from `tac.server`.
- **Keep content and credentials out of logs** - Never log message bodies, transcripts, memory context, agent responses, tool arguments or results, request bodies, credentials or `Authorization` headers, or unmasked phone numbers and emails. Log IDs and other metadata instead. Log through the core SDK's `get_logger()` (`tac.core.logging`, also exported as `tac.get_logger`). Its loggers scrub phone and email patterns as a safety net only once the core SDK's `setup_logging()` has installed its formatters: constructing `TAC` does that, but code that runs without `TAC`, such as a Lambda that only builds `AgentCoreLambdaProxy`, must call `setup_logging()` itself, as the AgentCore Lambda sample (`deploy/agentcore_aws_lambda/lambda/index.py`) does. Mask any address you do need with `mask_phone`, `mask_email` or `mask_address` (`tac.utils.redaction`).
- **Credentials come from configuration** - Twilio credentials come only through `TACConfig` or `TACConfig.from_env()`, and the Lambda proxy takes the Auth Token as its `twilio_auth_token` argument. AWS clients get their credentials from the standard AWS credential chain through boto3 and the `bedrock-agentcore` SDK; the package takes no AWS keys. The AgentCore Lambda sample reads the Twilio credentials from AWS Secrets Manager, and the Fargate samples take them as `NoEcho` CloudFormation parameters. Never put real credentials in code, examples, tests or fixtures: use obvious placeholders such as `test_token`, and keep `.env` files out of commits (only `.env.example` files are committed). Secret scanning with push protection is enabled on this repository.
- **Call AWS through its SDK clients** - The package itself calls only AWS: the proxy's `bedrock-agentcore` boto3 client (`invoke_agent_runtime`) and `AgentCoreRuntimeClient` (presigned WebSocket URLs), in the region from `aws_region`, `AWS_REGION` or the boto3 session. The connectors call only the Bedrock client, invoke function, Strands agent or WebSocket factory the app passes in, and Twilio is reached through the core SDK's clients. Never build a host, region or runtime ARN from webhook, message or tool input.
- **Validate input at the boundary** - The Lambda proxy checks a request before it forwards anything. The voice route parses the form into the core SDK's `TwiMLRequest` and answers a request without a `CallSid` with a 400. Both routes run only after the signature check passes. The webhook route answers a body that fails base64 or UTF-8 decoding (`base64.b64decode` is not strict, so it skips stray characters rather than rejecting them), isn't JSON, or has no conversation ID with a 400, and acknowledges event types other than `COMMUNICATION_CREATED` and `CONVERSATION_UPDATED` without forwarding them. Error responses carry only a generic message. Forwarded webhooks are then parsed by the core SDK's channels with its Pydantic models. In new code, parse Twilio payloads with the models in `tac.models` rather than reading raw dicts, and URL-encode (`urllib.parse.quote(value, safe="")`) or validate an ID before putting it in a URL path.
- **Locked and pinned dependencies** - Dependencies are locked in `uv.lock`, and CI installs the project with `uv sync --frozen`, so commit the lock file with any dependency change. CI's `Lockfile Hygiene` job also scans `uv.lock`. Dependabot opens weekly update PRs for uv (the root and the AgentCore Lambda sample's agent), the pip requirements of the AgentCore Fargate agent, the Lambda and CI's `.github/ci-requirements.txt`, and GitHub Actions, and Dependabot security updates are enabled. GitHub Actions are pinned to full commit SHAs with the version in a comment; pin new ones the same way.
- **Reviewed changes only** - `main` takes changes only through pull requests, with a code owner's approval (new pushes dismiss earlier approvals) and the required `All Checks Passed` status check. Force pushes to and deletion of `main` are blocked.

### Security Tests

These tests run in CI with the rest of `make test`:

- **Signature validation** - `tests/test_validation.py`, `TestTwilioSignatureValidator`:
  - `test_validate_missing_signature` and `test_validate_none_headers_dict` (a request without `X-Twilio-Signature` is rejected), and `test_validate_invalid_signature`.
  - `test_validate_form_encoded_content_type` and `test_validate_json_content_type` (a form body is checked as signed parameters, a JSON body as the raw string), and `test_validate_case_insensitive_headers`.
  - The URL the signature is checked against (the `test_construct_url_*` tests) and the body it covers (the `test_decode_request_body_*` tests, including invalid base64 and non-UTF-8 bodies).
- **Signature validation with real signatures** - `tests/test_signature_validation.py`, signed with a real Auth Token:
  - `TestRealSignatures`: signed form and JSON requests pass; a tampered form parameter or JSON body, another Auth Token, or a JSON body without `bodySHA256` fails.
  - `TestLambdaHandlerRejectsUnsigned`: `lambda_handler` answers a tampered, unsigned or `bodySHA256`-less webhook with a 403 without calling `invoke_agent_runtime`, and a tampered voice request with a 403 without issuing a presigned URL.
- **Memory tool scoping** - `tests/test_memory_tool.py`: `test_model_can_only_pass_query` and `test_profile_from_model_is_ignored` (the Strands memory tool searches only the session's profile, whatever profile the model asks for), and `test_session_without_profile_is_rejected`.
- **Inbound payload validation** - `tests/test_agentcore_lambda.py` - `TestAgentCoreLambdaProxyTwiML::test_missing_call_sid_returns_400`.
- **Log hygiene** - `tests/test_log_hygiene.py`:
  - `test_invalid_webhook_payload_is_not_logged`, `test_invalid_agent_frame_is_not_logged`, `test_agent_error_frame_is_not_logged` and `test_invalid_signature_does_not_log_query_string` (no message text, phone numbers or query strings in logs).
  - `test_failed_webhook_forward_logs_no_request_or_response_content`, `test_failed_twiml_logs_no_caller_details`, `test_failed_agent_call_logs_no_message_or_response_content` and `test_failed_agent_call_wrapping_an_aws_error_logs_no_response_content` (a failed AWS call logs its operation, status and error code, never the request or response, and no traceback that repeats them).
  - `test_validation_description_leaves_out_validator_messages_and_dict_keys` and `test_traceback_of_a_wrapped_aws_error_is_not_logged`.
  - `test_aws_server_logs_through_tac_logger` (log records go through the core SDK's formatters, which mask phone numbers and emails).

New security-relevant behaviour comes with a test listed here.

[github]: https://github.com/twilio/twilio-agent-connect-aws
