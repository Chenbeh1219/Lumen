# Lumen

Your English tutor and helper. The AI runs on your own PC, so your chats and your voice stay private.
You do not need an API key.

## Start

1. Double-click **Start Lumen.bat**. In VS Code, you can also open this folder and press **F5**.
2. The page opens in your browser: http://127.0.0.1:8765
3. Keep the black window open while you use Lumen. Close it to stop. This also gives the graphics memory back, for example to a game.

## What you can do

| Page | What it does | Try this |
|---|---|---|
| Chat | Answers your questions. Then it shows a short correction of your English below the answer. | "How can I make friends at university? I am shy" |
| Speak | A conversation with your voice. Choose a topic, click the microphone and talk. Lumen reads its answers aloud. | "Free talk" |
| Write | Checks essays, emails and IELTS answers. | Paste your text |
| Quiz | A short quiz for every day, and 15 grammar topics to practise. Nothing is locked. The questions follow your English level. | Click "Find my level" |
| Dictionary | Gives the Chinese translation, the English meaning and example sentences for a word. It suggests words while you type. | Type "beau" |
| Cards | Ten new words every day: five for your level and five for the IELTS exam. A click turns the card to the meaning in easy English. The Chinese only appears when you ask for it. | Say what the word means, then turn the card |
| Words | Saves new words and tests you on them. A word comes back after 1, 3, 7, 14, 30 and 60 days. | Select a word in any answer |

If your question is not clear, Lumen asks you first. It does not guess.
Choose how long the answers are, below the message box: **Short**, **Auto** or **Detailed**. With Auto, Lumen decides what your message needs.
This works on the Chat page and on the Speak page. If one answer is too short, click **More detail** below it.
On the Speak page, Lumen reads all of the answer aloud. Click **Stop reading** or the microphone when you have heard enough.
If you don't understand an answer, write "I still don't understand". Lumen then explains it in an easier way.
For the forms of a word, ask for example "past tense of teach", "plural of child" or "comparative of good". Lumen looks them up on your PC.
For questions with prices, times or dates, the AI only plans the steps. Lumen calculates them exactly and shows you how, because a small AI is bad at numbers. The AI has to find the same result twice. If it does not, the answer asks you to check the steps yourself.

### The quiz

There are six games: fill the gap, type the word, choose the right sentence, right or wrong, find the mistake, and put the words in order.

- The first time, 12 questions find your level, from A2 to C1. Then your level moves a little with every answer, and the next questions
  follow it. Click your level at the top to make the questions easier or harder.
- **Today's quiz** has 10 questions. The ones you get wrong come back after 1, 3 and 7 days. Topics that you often get wrong in your chats
  come more often.
- **Practise a topic**: choose one of 15 topics, such as past tenses or prepositions. You see the rules first, if you want, and then 8 questions.
  The percent shows how many questions of this topic you know, up to your level.
- **My mistakes** has the questions you got wrong. **Put words in order** gives you 8 sentences to build.
- One finished round is enough to keep your days in a row.

The questions and the reasons are not written by the AI. They are in `lumen/quiz_questions.txt`. You can add your own: the first lines
of that file show you how. Then start Lumen again.

### Lumen's voice

Open **Settings** and choose a voice. Then click "Listen to the voice".

- **Cori, UK English** is a natural British voice. It works on your PC, in every browser and without internet.
- The Windows voices, such as David and Zira, are American. They also work on your PC only.
- Voices marked "(online)" belong to your browser. They send the text that is read aloud to Google or Microsoft.

Cori was made by [Bryce Beattie](https://brycebeattie.com/files/tts/) from free LibriVox audiobooks (public domain).
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0) and [eSpeak NG](https://github.com/espeak-ng/espeak-ng) (GPL 3.0) make it speak.

### Open things

Type or say "open" and a name:

- Websites: "open YouTube", "open gaming websites", "search YouTube for English listening"
- Apps: "open Calculator", "open Word"
- Folders and files: "open Downloads", "open the file biology notes"
- Windows settings: "open Wi-Fi settings"
- Lumen's own pages: "open the dictionary", "show my words", "open my cards", "start today's quiz"

You can give any website your own short name on the Settings page.

Lumen only opens things. It cannot delete or change files, close apps or send messages. If a file is a program
(.exe, .bat, .py), Lumen shows it in its folder but does not run it.

### The dictionary

The dictionary has about 770,000 words and phrases and works without internet and without the AI. Its file, `data/dictionary.db`,
is made once by this command. It downloads about 105 MB and takes a few minutes. Close Lumen first:

    .venv\Scripts\python.exe build_dictionary.py

The data is free to use: Chinese translations from [ECDICT](https://github.com/skywind3000/ECDICT) (MIT licence), English meanings
from [Open English WordNet](https://en-word.net) (CC BY 4.0) and sentences from [Tatoeba](https://tatoeba.org) (CC BY 2.0).
It is not the Oxford dictionary, because Oxford's text is protected by copyright.

## If something goes wrong

| You see | Do this |
|---|---|
| "Lumen has an update" | Close the black window, double-click **Start Lumen.bat** again, then reload the page. |
| "The local AI is not running" | Open **Ollama** from the Start menu. |
| You don't want Ollama to start with Windows | Turn it off in Task Manager > Startup apps. Lumen starts it when it needs it. |
| Slow answers, or "not enough free memory" | Close games and other big apps. The AI needs about 3.5 GB of free graphics memory. |
| "The UK voice did not start" | Start Lumen again. Until then, Lumen reads aloud with a voice from your browser. |
| "The microphone is blocked" | Click the icon next to the page address and allow the microphone. |
| "Another program is using port 8765" | You don't have to do anything. Lumen opens on the next free port, such as 8766. |
| "The dictionary is not on this PC yet" | Close Lumen and run the command under "The dictionary" above. |
| A wrong answer or correction | This is a small AI, so it can make mistakes. Click "This is not a mistake", and check important facts. |

## Your data and your keys

- Your chats, mistakes, words and quiz results are saved in `data/lumen.db` on this PC. Delete that file to start fresh.
- To check facts, Lumen sends only the topic to Wikipedia. It looks up words on your PC. Only a word that is not in your dictionary
  is sent to a free online dictionary. You can turn both off on the Settings page.
- Lumen needs no API key. If you add an online service one day, put its key in a file called `.env`. Never put a key in the code.
  See `.env.example`.

## The files

| File | What it is for |
|---|---|
| `run.py` | Starts Lumen |
| `lumen/brain.py` | Decides what you want, then asks, opens or answers |
| `lumen/prompts.py` | The instructions for the AI. Change the wording here to change how Lumen talks, for example how long (`TALK`) |
| `lumen/coach.py` | Corrections, writing feedback, word meanings and quizzes |
| `lumen/launcher.py`, `lumen/places.py` | Finds and opens websites, apps, files and settings. Add websites in `places.py` |
| `lumen/lookup.py` | Finds checked facts for the answers |
| `lumen/quicktools.py`, `lumen/steps.py` | The time, the date and exact calculations. In a longer question, the AI writes the steps and `steps.py` calculates them |
| `lumen/daily.py`, `lumen/daily_words.txt` | The words of the day, with about 700 words. You can add your own to the text file |
| `lumen/english_notes.txt` | Checked notes about common English questions and typical mistakes, such as "borrow or lend", with easier explanations. You can add your own |
| `lumen/quiz.py` | The daily quiz, the topics, the games and your level |
| `lumen/quiz_questions.txt` | The questions of the quiz, with the rules and the reasons. You can add your own |
| `lumen/dictionary.py`, `build_dictionary.py` | Searches the dictionary, and makes its file |
| `lumen/forms.py` | Plurals, past tenses and comparatives. It also corrects mistakes in the dictionary, such as "sheeps" |
| `lumen/small_words.txt` | Explanations of grammar words like "the" and "because". You can edit them, then run `build_dictionary.py` again |
| `lumen/speech.py` | Turns your voice into text, on this PC |
| `lumen/voice.py` | Reads text aloud with the UK voice, on this PC |
| `lumen/server.py`, `web/` | The page you see |
| `old_version/` | Your first chatbot, unchanged |

## For developers

Run the tests (no AI needed): `.venv\Scripts\python.exe -m unittest discover tests`

Compare AI models: `.venv\Scripts\python.exe tests\compare_models.py qwen3.5:4b another-model`

To use another model, download it with `ollama pull name`, then put `LUMEN_MODEL=name` in `.env`.
