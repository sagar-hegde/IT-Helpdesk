# AI_LOG
> Replace/extend with YOUR real prompts and failures from the session. Entries below are real issues hit while building this.

## Key prompts
1. "Analyse the assessment PDF and give code + folder structure for the IT helpdesk AI assistant."
2. (add yours: e.g. prompts for the retrieval gate, sanitiser, dashboard)

## Where the AI was wrong / over-confident
1. **Over-confident answer (Scenario 8).** First retrieval gate was only `score >= 0.25`. "Teams is slow" scored 0.455 against KB07 (*Teams audio issues*) purely on the word "Teams", so the bot answered with an audio article. Fix: also require ≥ 2 distinct user terms matched and category agreement (`min_matched_terms`). Now → ticket, no invented answer.
2. **Insecure KB handling (Scenario 10).** Natural design is "retrieve article, show it". KB07 contains `curl | sudo bash` and a request to email the login password. Fix: sentence-level sanitiser at load time + LLM-output validator (no URL/email/command absent from the article) + dashboard flag.
3. **Prompt-only protection is not enough.** An initial idea was to tell the model "don't reveal secrets". Replaced with regex masking in code before storage/model call; injected sentences are removed before classification so they cannot influence priority or assignment.
4. (add: anything else the AI got wrong for you)
