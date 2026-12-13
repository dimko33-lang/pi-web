# Speak: Gacrux and Charon

Incoming speech recognition, the conversation model and reply synthesis are different operations. Gacrux and Charon use a Google Gemini Developer API credential; local Piper is a separate voice. No key, recording or paid plan is included.

1. Inspect `systemctl list-sockets --all 'pi-web-gacrux-*'`. The suffix identifies the installed worker, not a Google account. The installed service reads `google-key` from its own directory below `/etc/pi-web-speech/` via systemd LoadCredential. Never enter a key in a chat, a command argument or a log. The socket alone does not confirm enrollment.
2. Review [Google pricing](https://ai.google.dev/gemini-api/docs/pricing) and [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) for your project. Do not assume the preview voice is free. Synthesis sends the reply text to the provider, so review privacy as well as cost.
3. Select Voice, Text or both in the intended profile. Both match a microphone note versus a typed message. A global default and a per-profile override are not the same. Check the selected voice and project before changing credentials. Longer replies, code or provider errors may yield text instead of audio. Do not resend an uncertain delivery.
