#!/bin/sh
# claude-agent.sh   one job for Claude Code: the group folder's brief.txt is the whole task. Uses the login `claude` has.
#   CLAUDE_MODEL (claude-opus-5-6)   CLAUDE_EFFORT (medium; low is enough for the readers)   CLAUDE_MAX_USD (empty: no limit for one job, at list price)
# Your own settings, plugins and connected servers stay out: they cost tokens on every turn and can change what the agent does. A session that
# starts the runner from inside Claude Code passes on variables that belong to that session; they are dropped.
for v in $(env | grep -oE '^(CLAUDECODE|CLAUDE_CODE_[A-Z_]*)='); do
  v=${v%=}
  case $v in CLAUDE_CODE_OAUTH_TOKEN|CLAUDE_CODE_USE_*) ;; *) unset "$v" ;; esac
done
exec claude -p "$(cat brief.txt)" --model "${CLAUDE_MODEL:-claude-opus-5-6}" --effort "${CLAUDE_EFFORT:-medium}" --permission-mode auto \
  --strict-mcp-config --disable-slash-commands --setting-sources local ${CLAUDE_MAX_USD:+--max-budget-usd "$CLAUDE_MAX_USD"} \
  --output-format json > claude-result.json
