D=/d1home/.claude/projects/-srv-ai-dashboard-workspaces-zz-d1test; T=$D/zz-hooktest.jsonl; : > $T
ev(){ echo "{\"hook_event_name\":\"Stop\",\"transcript_path\":\"$T\"}"; }
add(){ printf '%s\n' "{\"type\":\"assistant\",\"uuid\":\"u$1\",\"timestamp\":\"2026-12-21T10:00:0$1.000Z\",\"message\":{\"content\":[{\"type\":\"text\",\"text\":\"$2\"}],\"usage\":{\"input_tokens\":10,\"output_tokens\":5}}}" >> $T; }
size(){ stat -c %s /var/lib/aidash-term/chat-7684/transcript.jsonl; }
echo "1) ROOT hook alone (no room folder allowed):"; ev | python3 /usr/local/sbin/aidash-chat-hook 7684 Stop; add 1 "reply-seen-by-root-hook"; ev | python3 /usr/local/sbin/aidash-chat-hook 7684 Stop; echo "   copied bytes: $(size)  state file: $(ls /var/lib/aidash-term/chat-7684/tr.state 2>&1 | head -c 60)"
echo "2) Darja 1 wrapper:"; ev | python3 /d1home/aidash-chat-hook-d1 7684 Stop; add 2 "Hello from the room, this text must reach the chat"; ev | python3 /d1home/aidash-chat-hook-d1 7684 Stop; echo "   copied bytes: $(size)"
echo "3) forbidden path with the wrapper:"; : > /tmp/evil.jsonl; echo '{"hook_event_name":"Stop","transcript_path":"/tmp/evil.jsonl"}' | python3 /d1home/aidash-chat-hook-d1 7684 Stop; printf '%s\n' '{"type":"assistant","uuid":"x","message":{"content":[{"type":"text","text":"SHOULD-NOT-APPEAR"}]}}' >> /tmp/evil.jsonl; echo '{"hook_event_name":"Stop","transcript_path":"/tmp/evil.jsonl"}' | python3 /d1home/aidash-chat-hook-d1 7684 Stop; echo "   copied bytes (same as before = refused): $(size)"
rm -f $T /tmp/evil.jsonl
