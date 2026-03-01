#!/usr/bin/env -S uv run
# /// script
# dependencies = []
# ///

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path


KNOWN_PARAMS = {"query"}

SYSTEM_PROMPT = (
    "You are a web research assistant. Search the web to find the information "
    "requested by the user. Be thorough: perform multiple searches if needed "
    "to fully answer the query. Return a clear, well-structured summary of "
    "what you found, citing sources with URLs. Focus on facts and direct "
    "answers rather than hedging."
)

MAX_USES = 3
MAX_TOKENS = 4096
ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"


def call_api(api_key: str, model: str, messages: list) -> dict:
    """Send a single request to the Anthropic Messages API and return the parsed response."""
    payload = json.dumps(
        {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "system": SYSTEM_PROMPT,
            "messages": messages,
            "tools": [
                {
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": MAX_USES,
                }
            ],
        }
    ).encode()

    request = urllib.request.Request(
        ANTHROPIC_API_URL,
        data=payload,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )

    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())


def execute_web_search(api_key: str, model: str, query: str) -> str:
    """Call the Anthropic Messages API with the web_search tool, handling the
    pause_turn continuation loop so multi-search turns complete fully."""
    messages = [{"role": "user", "content": query}]

    # The API may return pause_turn if the turn is long-running. We feed the
    # response back as-is to let Claude continue until it finishes.
    iteration = 0
    final_text_parts: list[str] = []

    while True:
        iteration += 1
        print(
            f"[stavrobot] web_search API call #{iteration} (model: {model}, max_uses: {MAX_USES})",
            file=sys.stderr,
        )

        try:
            result = call_api(api_key, model, messages)
        except urllib.error.HTTPError as error:
            error_body = error.read().decode()
            print(
                f"[stavrobot] web_search API error {error.code}: {error_body}",
                file=sys.stderr,
            )
            print(f"Anthropic API error {error.code}: {error_body}", file=sys.stderr)
            sys.exit(1)

        search_queries: list[str] = []
        final_text_parts = []
        for block in result["content"]:
            if block["type"] == "text":
                final_text_parts.append(block["text"])
            elif block["type"] == "server_tool_use" and block["name"] == "web_search":
                search_queries.append(block["input"]["query"])

        if search_queries:
            quoted = ", ".join(f'"{q}"' for q in search_queries)
            print(f"[stavrobot] web_search queries: {quoted}", file=sys.stderr)

        stop_reason = result["stop_reason"]
        input_tokens = result["usage"]["input_tokens"]
        output_tokens = result["usage"]["output_tokens"]
        print(
            f"[stavrobot] web_search API call #{iteration} done"
            f" (stop_reason: {stop_reason},"
            f" input_tokens: {input_tokens},"
            f" output_tokens: {output_tokens})",
            file=sys.stderr,
        )

        if stop_reason == "pause_turn":
            print("[stavrobot] web_search pause_turn received, continuing...", file=sys.stderr)
            messages = [
                *messages,
                {"role": "assistant", "content": result["content"]},
                {"role": "user", "content": "Continue."},
            ]
        else:
            break

    return "".join(final_text_parts)


def main() -> None:
    """Read a search query from stdin, call the Anthropic web search API, and
    write the result as JSON to stdout."""
    params = json.load(sys.stdin)

    unknown = set(params) - KNOWN_PARAMS
    if unknown:
        print(f"Unknown parameters: {', '.join(sorted(unknown))}", file=sys.stderr)
        sys.exit(1)

    if "query" not in params:
        print("Missing required parameter: query", file=sys.stderr)
        sys.exit(1)

    if not isinstance(params["query"], str):
        print("Parameter 'query' must be a string", file=sys.stderr)
        sys.exit(1)

    query = params["query"]

    config = json.loads(Path("../config.json").read_text())
    api_key = config["anthropic_api_key"]
    model = config["model"]

    print(f"[stavrobot] web_search called: {query}", file=sys.stderr)

    result = execute_web_search(api_key, model, query)

    json.dump({"result": result}, sys.stdout)


main()
