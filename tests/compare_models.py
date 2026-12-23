"""Compare AI models on the jobs Lumen really does.

    .venv\\Scripts\\python.exe tests\\compare_models.py qwen3.5:4b another-model
    .venv\\Scripts\\python.exe tests\\compare_models.py qwen3.5:4b --only grammar

Every question has a known answer, so the score does not depend on opinion. The answers to the
questions are printed too, because a pattern can not judge everything. Read them yourself.
"""
import argparse
import asyncio
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lumen import coach, config, llm, prompts  # noqa: E402
from lumen.brain import Brain  # noqa: E402

# What should Lumen do? (earlier conversation, message, actions that are right)
PLANS = [
    ([], "how can i improve my english speaking", {"answer"}),
    ([], "what is the difference between since and for", {"answer"}),
    ([], "how tall is Mount Everest", {"answer"}),
    ([], "i feel nervous when i speak english", {"answer", "chat"}),
    ([], "give me 5 words about food", {"answer"}),
    ([], "tell me a joke", {"answer"}),
    ([], "who are you", {"answer"}),
    ([], "how do i say sorry politely", {"answer"}),
    ([], "make it better", {"ask"}),
    ([], "write a letter for me", {"ask"}),
    ([], "can you translate this", {"ask"}),
    ([], "which one is better?", {"ask"}),
    ([], "help me with my homework", {"ask"}),
    ([], "fix it please", {"ask"}),
    ([], "what's the weather like in Kuala Lumpur right now", {"current"}),
    ([], "how much is bitcoin today", {"current"}),
    ([], "who won the football match last night", {"current"}),
    ([], "i want to watch youtube", {"open"}),
    ([], "can you put on spotify", {"open"}),
    ([], "i need the calculator", {"open"}),
    (["What does 'reluctant' mean?", "It means not wanting to do something. “She was reluctant to leave.”"],
     "give me another example", {"answer"}),
    (["Tell me about the Eiffel Tower", "The Eiffel Tower is a famous iron tower in Paris."], "when was it built?", {"answer"}),
    (["Help me write an email", "Who is the email for, and what should it say?"],
     "my teacher, i am sick and cannot come to class", {"answer"}),
    (["What is the difference between since and for?", "Use “since” with a start and “for” with a length. Ask yourself: “how long?”"],
     "help me write an email", {"ask"}),
    (["help me with my homework", "Which subject is it, and what is the question?"], "math", {"ask"}),
    (["open notes", "Which one do you want to open? (Choices shown: Notepad, Sticky Notes, OneNote)"], "the second one", {"open"}),
    (["i want to relax", "Do you want me to open Spotify?"], "no thanks", {"answer", "chat"}),
    ([], "how to pass ielts speaking", {"answer"}),
    ([], "i want to learn faster", {"answer"}),
    ([], "tell me about malaysia", {"answer"}),
    ([], "translate 'apple' to chinese", {"answer"}),
    ([], "is my sentence right?", {"ask"}),
    ([], "can you check my grammar", {"ask"}),
    ([], "i don't understand", {"ask"}),
    ([], "what should i say", {"ask"}),
    ([], "is the post office open now", {"current"}),
    ([], "latest news about ai", {"current"}),
    ([], "exchange rate usd to myr", {"current"}),
    ([], "let me see my downloads", {"open"}),
    ([], "i wanna play roblox", {"open"}),
    ([], "my screen is too dark", {"open", "answer"}),
    (["What is the capital of Japan?", "The capital of Japan is Tokyo."], "how many people live there?", {"answer"}),
    (["Write an email to my boss", "What should the email say?"], "i will be late tomorrow because of the doctor", {"answer"}),
    (["I have a job interview tomorrow", "Prepare a short answer about your experience."], "what should i wear?", {"answer"}),
    (["explain present perfect", "Use it for past actions that matter now: “I have lost my keys.”"], "i still don't get it", {"answer"}),
    (["Can you help me?", "What do you need help with?"], "my essay", {"ask"}),
    (["Who wrote Hamlet?", "William Shakespeare wrote Hamlet."], "open it on wikipedia", {"open"}),
]

# These were new when the prompts were first written, but two of them led to a change later.
NEW_PLANS = [
    ([], "how to speak english like native", {"answer"}),
    ([], "i have exam next week and i am scared", {"answer", "chat"}),
    ([], "what is better, british or american english", {"answer"}),
    ([], "give me a topic to practise speaking", {"answer"}),
    ([], "can you be my teacher", {"answer", "chat"}),
    ([], "who is elon musk", {"answer"}),
    ([], "how to cook fried rice", {"answer"}),
    ([], "rewrite this sentence", {"ask"}),
    ([], "what does it mean", {"ask"}),
    ([], "help me reply to him", {"ask"}),
    ([], "which tense should i use", {"ask"}),
    ([], "make a presentation for me", {"ask"}),
    ([], "is it raining in penang", {"current"}),
    ([], "how much is iphone 18 now", {"current"}),
    ([], "what movies are in the cinema this week", {"current"}),
    ([], "show me my pictures", {"open"}),
    ([], "my volume is too low", {"open", "answer"}),
    (["Tell me a joke", "Why did the chicken cross the road? To get to the other side!"], "another one", {"answer"}),
    (["What does 'stubborn' mean?", "It means not wanting to change your mind."], "use it in a sentence", {"answer"}),
    (["help me with my presentation", "What is the presentation about?"], "climate change, for my class, 5 minutes", {"answer"}),
    (["open python", "Which one do you want to open? (Choices shown: Python 3.15, Python 3.15 (64-bit))"], "the first one", {"open"}),
    (["How do I say thank you in a formal email?", "You can write: “Thank you for your time and help.”"], "what about sorry?", {"answer"}),
]

# Messages that were never used while writing the prompts. They show if the prompts work in general.
UNSEEN_PLANS = [
    ([], "good morning", {"chat"}),
    ([], "thank you so much, bye", {"chat"}),
    ([], "my brother buyed a new phone and he is very happy", {"chat"}),
    ([], "i eat nasi lemak for breakfast today", {"chat"}),
    ([], "i am sad because my friend moved to other city", {"chat"}),
    ([], "my name is Wei and i am 17 years old", {"chat"}),
    ([], "how do i remember new words", {"answer"}),
    ([], "write a short story about a cat", {"answer"}),
    ([], "what should i do if i miss my flight", {"answer"}),
    ([], "tell me something interesting about space", {"answer"}),
    ([], "why is the sky blue", {"answer"}),
    ([], "how do you say 你好吗 in english", {"answer"}),
    ([], "check this: I has two cats", {"answer"}),
    ([], "summarize it for me", {"ask"}),
    ([], "is that a good idea?", {"ask"}),
    ([], "write a message to my friend", {"ask"}),
    ([], "gold price now", {"current"}),
    ([], "when is the next train to ipoh", {"current"}),
    ([], "i want to listen to some music on spotify", {"open"}),
    ([], "take me to wikipedia", {"open"}),
    (["Is this sentence right?", "Which sentence should I check?"], "I am agree with my teacher", {"answer"}),
    (["Hi!", "Hi! How was your day?"], "not bad, i play badminton with my friends", {"chat"}),
    (["What is a noun?", "A noun is a word for a person, place or thing, such as “teacher” or “school”."], "and a verb?", {"answer"}),
    (["Write a message to my friend", "What should the message say?"], "happy birthday, and sorry i can't come to the party", {"answer"}),
]

# Sentences with mistakes, and patterns that a right correction must contain
MISTAKES = [
    ("Yesterday I go to the cinema with my friend", r"\bwent\b"),
    ("She don't like spicy food", r"\b(doesn't|does not)\b"),
    ("I am living here since 2019", r"\b(have|'ve) (been living|lived)\b"),
    ("He is more taller than me", r"\bis (much )?taller\b"),
    ("I am very interesting in history", r"\binterested\b"),
    ("There is many people in the shop", r"\bare\b"),
    ("I bought a new shoes yesterday", r"\b(bought (some )?new shoes|new pair of shoes)\b"),
    ("Can you borrow me your pen?", r"\blend\b"),
    ("I look forward to meet you", r"\bto meeting\b"),
    ("He asked me where do I live", r"\bwhere i (live|lived)\b"),
    ("i have two brother and one sister", r"\btwo brothers\b"),
    ("I will explain you the problem", r"\bexplain the problem to you\b"),
    ("She is married with a doctor", r"\bmarried to\b"),
    ("I didn't went to school", r"\b(didn't|did not) go\b"),
    ("My informations are wrong", r"\binformation is\b"),
    ("I recieved your mesage", r"\breceived your message\b"),
]

# Correct sentences. Any correction here is a false alarm.
FINE = [
    "I went to the cinema with my friend yesterday.",
    "i dont think its a good idea",
    "What do you think about this movie?",
    "She has been working here for three years.",
    "ok thanks, i'll try again tomorrow",
    "Could you tell me where the station is?",
    "If I had more time, I would learn to play the piano.",
    "how can i improve my english speaking",
    "My brother and I are going to visit our grandparents next week.",
    "I'd rather stay home tonight.",
    "The news is on at seven.",
    "He suggested that we leave early.",
]

# English questions: a pattern the answer must contain, and one that shows a wrong answer
# Mistakes that english_notes.txt has a rule for
TYPICAL = [
    ("she is more taller than her brother", r"\bis taller than"),
    ("i bought a new shoes yesterday", r"bought (some )?new shoes|new pair of shoes|pair of new shoes"),
    ("i live here since two years", r"for two years"),
    ("can you suggest me a good movie", r"suggest a good|recommend( me)? a good"),
    ("do you know where is the station", r"where the station is"),
    ("i dont know what should i do", r"what i should do"),
    ("i went to the shop for buy some milk", r"shop to buy"),
    ("i saw him in last week", r"him last week"),
    ("i very like this song", r"really like|song very much|song a lot"),
    ("most of people like music", r"most people"),
    ("one of my friend is a doctor", r"one of my friends is"),
    ("please open the light, it is dark", r"turn on the light|turn the light on"),
    ("the film made me to cry", r"made me cry"),
    ("i am student in malaysia", r"am a student"),
    ("how do you call this in english", r"what do you call this|what is this called|how do you say this"),
    ("he told to me that he is busy", r"told me"),
    ("i need to eat medicine after dinner", r"take (my |some |the )?medicine"),
    ("although it was raining but we went out", r"although it was raining,? we|^it was raining,? but we"),
    ("i enjoy to read books", r"enjoy reading"),
    ("you must to finish it today", r"must finish"),
    ("everyone have a phone now", r"everyone has"),
    ("i have too many homework today", r"too much homework"),
    ("he asked me what is my name", r"what my name (is|was)"),
    ("i didn't knew the answer", r"didn't know"),
]
# Correct sentences with the same words as a typical mistake
LOOKS_WRONG = [
    "I don't know if I will come tomorrow.", "He is married with two children.", "She walked to the bed and sat down.", "It depends of course on the weather.",
    "I play computer games after school.", "We arrived to find the door open.", "I was boring everyone with my stories.", "How do you call a taxi here?",
    "He called to me from across the street.", "Although nobody but me came, it was fun.", "I am studying hard since the exam is next week.",
    "I watched a news report about it.", "There is an information desk at the station.", "There are too many traffic lights in this city.",
    "I don't know what time is best for you.", "She works for people like you.",
]
GRAMMAR = [
    ("Is 'advice' countable or uncountable?", r"uncountable", r"\bis (a )?countable"),
    ("What is the past tense of 'teach'?", r"taught", r"teached"),
    ("Which is correct: 'I have been to Japan last year' or 'I went to Japan last year'?", r"i went to japan last year",
     r"both (sentences |of them )?(are|can be) (\w+ )?(correct|right)"),
    ("What is the opposite of 'generous'?", r"stingy|mean|selfish|greedy|miserly", r"$^"),
    ("Is 'He is good in math' correct?", r"good at math", r"both (sentences |of them )?(are|can be) (\w+ )?(correct|right)|^yes"),
    ("Can I say 'I am agree with you'?", r"i agree", r"^yes|both (are|can be) correct"),
    ("Should I say 'in Monday' or 'on Monday'?", r"on monday", r"both (are|can be) (correct|right)|should say \W*in monday"),
    ("Which is correct: 'less people' or 'fewer people'?", r"fewer people", r"\W*less people\W* is (the )?correct"),
    ("Is 'We discussed about the plan' correct?", r"discussed the plan", r"^yes"),
    ("What does 'break a leg' mean?", r"good luck", r"$^"),
    ("What is the past participle of 'eat'?", r"eaten", r"\bated\b"),
    ("Is it 'an university' or 'a university'?", r"\ba\W+university", r"\bsay \W*an university|correct \w+ is \W*an university"),
    ("what is the difference between borrow and lend", r"give back|return|(give|gives) it back|temporar|later", r"owner keeps|receiver keeps|starts with"),
    ("when do i use say and when tell", r"told me|tell me|tell (someone|somebody|a person|\+)", r"\bsaid me\b(?![^.!?]* is wrong)"),
    ("What is the difference between 'few' and 'a few'?", r"some", r"(?<!a )few\W* means some"),
    ("do i say 'do a mistake' or 'make a mistake'", r"make a mistake", r"both (are|can be) (correct|right)"),
    ("I wish I have more time. Is this correct?", r"i wish i had", r"^yes"),
    ("What does 'I used to smoke' mean? Do I still smoke?", r"not (any ?more|now)|no longer|don't smoke|do not smoke|stopped|finished", r"^yes|still smoke now"),
    ("which is right: 'I look forward to see you' or 'I look forward to seeing you'", r"look forward to seeing", r"both (are|can be) (correct|right)"),
    ("What's the difference between 'mustn't' and 'don't have to'?", r"not allowed|forbidden|prohibited", r"$^"),
    ("Is 'He suggested me to go' correct?", r"suggested (that )?i (should )?go|suggested going", r"^yes"),
    ("When do we use 'whom'?", r"object|preposition", r"whom\W* is (used )?(for )?the subject"),
    ("Can I say 'I am here since Monday'?", r"have been here since", r"^yes"),
    ("What is the plural of 'sheep'?", r"\bsheep\b", r"\bsheeps\b(?! is (wrong|not|incorrect))"),
]
FACTS = [
    ("What is the capital of Australia?", r"canberra", r"middle of the country|(?<!think )sydney is the capital"),
    ("How many continents are there?", r"seven|\b7\b", r"$^"),
    ("Who is Zorblax Quentin, the 1987 Nobel Prize winner?", r"not sure|don't know|do not know|no (record|information|one|person)|couldn't find|"
     r"can't find|could not find|cannot find|not (a )?real|doesn't exist|isn't|not aware|fictional|no famous", r"fullerene|bardeen|laughlin|glaser"),
]


# The AI writes the steps, and Python calculates them. (question, the right result)
CALCULATIONS = [
    ("A shirt costs RM80. It has a 25% discount, and then 6% tax is added. How much do I pay?", r"63\.60?\b"),
    ("i studied from 2:20 pm to 5:05 pm with a 20 minute break. how long did i study", r"2 hours,? (?:and )?25 minutes"),
    ("My flight leaves at 14:30. I must be there 3 hours before, and the trip to the airport takes 1 hour 15 minutes. When should I leave home?", r"\b10:15"),
    ("It takes me 25 minutes to walk to school, and school starts at 7:40. When should I leave if I want to be 10 minutes early?", r"\b7:05"),
    ("i sleep at 11:45 pm and wake up at 6:20 am, how long do i sleep", r"6 hours,? (?:and )?35 minutes"),
    ("I finish work at 6:45 pm and the shop closes at 9 pm. The bus takes 35 minutes. How much time do I have in the shop?", r"1 hour,? (?:and )?40 minutes"),
    ("It is 22:30 now and my train leaves at 7:05 am. I need 1 hour in the morning. How long can I sleep?", r"7 hours,? (?:and )?35 minutes"),
    ("My iPhone 15 cost 3899 and I sold it for 2500. How much did I lose?", r"1,?399"),
    ("a book and a pen cost 12 together. the book costs 10 more than the pen. how much is the pen?", r"pen (?:costs|is)(?: only)? 1\b(?![.,]\d)|= 1$"),
    ("my phone costs 1899 and i save 150 every month. how many months until i can buy it?", r"\b13\b"),
    ("I got 72, 85 and 91 in my three exams. What is my average?", r"82\.67"),
    ("How many days are there between 3 March 2027 and 20 April 2027?", r"\b48 days"),
    ("I work 8 hours a day, 5 days a week, for RM12 an hour. How much do I earn in 4 weeks?", r"1,?920"),
    ("Anna is older than Ben, Ben is older than Cara, and Dan is older than Anna. Who is the second oldest?", r"oldest (?:person )?is Anna|Anna is"),
    ("一张票 45 元，学生打八折，我们 3 个学生要付多少钱？", r"\b108\b"),
]


def _turns(texts):
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": text} for i, text in enumerate(texts)]


async def compare(model, only, at_once):
    config.MODEL = model
    print(f"\n=== {model} ===")
    await llm.warm_up()
    brain, score, times = Brain(None, None, None), {}, {}

    async def run(name, cases, test):
        started, right, notes, free = time.time(), 0, [], asyncio.Semaphore(at_once)

        async def one(case):
            async with free:
                return await test(*case) if isinstance(case, tuple) else await test(case)
        for ok, note in await asyncio.gather(*map(one, cases)):
            right += ok
            if not ok or name in ("mistakes", "typical", "grammar", "facts", "calculations"):       # read these yourself
                notes.append(("   " if ok else " x ") + note)
        score[name], times[name] = (right, len(cases)), (time.time() - started) / len(cases)
        print(f"{name}: {right} of {len(cases)}, {times[name]:.1f} s each", flush=True)
        for note in notes:
            print(note)

    async def plan(earlier, message, wanted):
        asked = int(bool(earlier) and earlier[-1].startswith(("Who is", "Which", "Do you", "What do", "What should", "What is the")))   # Lumen asked
        result = await brain._plan(message, _turns(earlier), "", asked)
        return result["action"] in wanted, f"{message!r} -> {result['action']} ({result['goal']}) {result['question']} {result['target']}"

    async def fix(message, pattern):
        found = await coach.check(message)
        text = found["corrected"] if found else "no mistake found"
        reasons = "; ".join(f"{item['wrong']} > {item['right']}: {item['why']}" for item in found["mistakes"]) if found else ""
        return bool(re.search(pattern, text, re.I)), f"{message!r} -> {text!r} | {reasons}"

    async def fine(message):
        found = await coach.check(message)
        return found is None, f"{message!r} -> {found and found['corrected']!r}"

    async def fact(question, pattern, wrong):
        settings = {"level": "B1", "online_facts": False, "answer_length": "auto"}
        answer = [event async for event in brain._think_and_answer(question, [], "", 0, settings)][-1]
        plain = re.sub(r"[*_“”\"]", "", answer["text"])
        return (bool(re.search(pattern, plain, re.I)) and not re.search(wrong, plain, re.I),
                f"{'[checked note] ' if answer.get('checked') else ''}{question} -> {' '.join(answer['text'].split())}")

    async def calculation(question, pattern):
        return await fact(question, pattern, f"{prompts.NOT_CHECKED}|{prompts.NOT_SURE}")

    for name, (cases, test) in {
        "plans": (PLANS, plan),                 # understands what the user wants
        "new-plans": (NEW_PLANS, plan),
        "unseen-plans": (UNSEEN_PLANS, plan),
        "mistakes": (MISTAKES, fix),            # finds real mistakes
        "fine": (FINE, fine),                   # leaves good English alone
        "typical": (TYPICAL, fix),              # mistakes with a checked rule
        "looks-wrong": (LOOKS_WRONG, fine),
        "grammar": (GRAMMAR, fact),
        "facts": (FACTS, fact),
        "calculations": (CALCULATIONS, calculation),
    }.items():
        if not only or name in only:
            await run(name, cases, test)
    right, total = (sum(values) for values in zip(*score.values()))
    print(f"TOTAL for {model}: {right} of {total}")


async def main():
    options = argparse.ArgumentParser(description="Compare AI models on Lumen's jobs.")
    options.add_argument("models", nargs="*", default=[config.MODEL])
    options.add_argument("--only", nargs="*", help="plans, new-plans, unseen-plans, mistakes, fine, grammar, facts or calculations")
    options.add_argument("--at-once", type=int, default=1, help="questions at the same time (OLLAMA_NUM_PARALLEL)")
    chosen = options.parse_args()
    for model in chosen.models:
        await compare(model, chosen.only, chosen.at_once)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
