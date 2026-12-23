# Lumen Word Chat

A local HTML/CSS chatbot interface backed by the trained Python next-word model. It routes greetings directly, sends creative writing prompts to the local generator, and can retrieve up to three short, sourced Wikipedia notes for information questions. Short follow-ups can reuse the previous topic. The next-word model is not used as a factual answer generator because it has not been trained for that task.

## Run in PyCharm

1. Open `web_chat.py` in PyCharm.
2. Run it with the Python interpreter that can read the files in this folder.
3. Open `http://127.0.0.1:8765/` in a browser.

Keep the `web_chat.py` run process running while you chat. If you open `index.html` through PyCharm's preview instead, the page still sends API requests to port 8765; opening the Python server URL above is the simplest route.

The server is a small Python standard-library app bound to `127.0.0.1`, so the page is available on this computer only. Python's `http.server` tools are intended for simple local use, not production hosting.

## How the pieces fit

- `index.html` contains the chat page.
- `style.css` provides the responsive light theme.
- `app.js` handles greetings in the browser, sends creative prompts to the Python JSON endpoint, and looks up knowledge questions with Wikipedia's public CORS API.
- Knowledge lookups check up to six search results, rank them using words from the question and article title, and show only the best three close matches. If no result passes the relevance check, the chat says so instead of presenting an unrelated page.
- Browser lookups stop after 4.5 seconds and creative generation stops after 5 seconds; the chat always clears its typing indicator after success or failure.
- `web_chat.py` loads `next_word_model.json`, generates creative continuations, and applies the same relevance filter if its research API route is used.
- `next_word_model.py` contains the model and its saved-weight loader.

When **Live Wikipedia notes** is enabled, information questions are sent to the Wikipedia API. The interface displays the search phrase and source links. This retrieves current notes for each question; it does not train the local model on the whole internet. The local model was trained on Tiny Shakespeare and *Alice's Adventures in Wonderland*. It learns short literary patterns and does not turn into a general factual assistant.

## Online references

- Python HTTP server documentation: https://docs.python.org/3/library/http.server.html
- MDN form submission with JavaScript: https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Forms/Sending_forms_through_JavaScript
- MediaWiki search API: https://www.mediawiki.org/wiki/API:Search
- MediaWiki cross-site requests: https://www.mediawiki.org/wiki/API:Cross-site_requests
- MediaWiki API etiquette: https://www.mediawiki.org/wiki/API:Etiquette/en
- Project Gutenberg eBook #11 (Alice's Adventures in Wonderland): https://www.gutenberg.org/ebooks/11
