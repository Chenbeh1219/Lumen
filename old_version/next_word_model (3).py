"""A tiny word-token Transformer language model trained from online text.

The model predicts the next token (usually a word, sometimes punctuation) from
Tiny Shakespeare. It keeps the scalar-autograd GPT style of MiniChat, but uses
a small vocabulary and context so it can run in plain Python.
"""

import argparse
import json
import math
import random
import re
import urllib.request
from collections import Counter
from pathlib import Path


DATA_URL = "https://raw.githubusercontent.com/karpathy/char-rnn/master/data/tinyshakespeare/input.txt"
DATA_PATH = Path(__file__).with_name("tinyshakespeare.txt")
ALICE_URL = "https://raw.githubusercontent.com/alx-exploreai-academy/Public-Data/master/Data/classification_sprint/alice_in_wonderland.txt"
ALICE_PATH = Path(__file__).with_name("alice_in_wonderland.txt")
CORPUS_PATH = Path(__file__).with_name("expanded_training_corpus.txt")
WEIGHTS_PATH = Path(__file__).with_name("next_word_model.json")
SAMPLE_PATH = Path(__file__).with_name("next_word_sample.txt")
TRAIN_STEPS = 10_000
VOCAB_LIMIT = 256
N_LAYER = 1
N_EMBD = 8
N_HEAD = 2
HEAD_DIM = N_EMBD // N_HEAD
BLOCK_SIZE = 6


class Value:
    __slots__ = ("data", "grad", "_children", "_local_grads")

    def __init__(self, data, children=(), local_grads=()):
        self.data = data
        self.grad = 0.0
        self._children = children
        self._local_grads = local_grads

    def __add__(self, other):
        other = other if isinstance(other, Value) else Value(other)
        return Value(self.data + other.data, (self, other), (1.0, 1.0))

    def __mul__(self, other):
        other = other if isinstance(other, Value) else Value(other)
        return Value(self.data * other.data, (self, other), (other.data, self.data))

    def __pow__(self, exponent):
        return Value(self.data**exponent, (self,), (exponent * self.data ** (exponent - 1),))

    def log(self):
        return Value(math.log(self.data), (self,), (1.0 / self.data,))

    def exp(self):
        result = math.exp(self.data)
        return Value(result, (self,), (result,))

    def relu(self):
        return Value(max(0.0, self.data), (self,), (float(self.data > 0.0),))

    def __neg__(self):
        return self * -1.0

    def __radd__(self, other):
        return self + other

    def __sub__(self, other):
        return self + (-other)

    def __rsub__(self, other):
        return other + (-self)

    def __rmul__(self, other):
        return self * other

    def __truediv__(self, other):
        return self * other**-1

    def __rtruediv__(self, other):
        return other * self**-1

    def backward(self):
        topo = []
        visited = set()

        def build(node):
            if node not in visited:
                visited.add(node)
                for child in node._children:
                    build(child)
                topo.append(node)

        build(self)
        self.grad = 1.0
        for node in reversed(topo):
            for child, local_grad in zip(node._children, node._local_grads):
                child.grad += local_grad * node.grad


def download_corpus():
    if CORPUS_PATH.exists() and CORPUS_PATH.stat().st_size > 0:
        return CORPUS_PATH.read_text(encoding="utf-8")

    headers = {
        "User-Agent": "MiniChatNextWord/1.1 (educational local model; public-domain text fetch) Python-urllib"
    }
    sources = []
    for label, url, cache_path in (
        ("Tiny Shakespeare", DATA_URL, DATA_PATH),
        ("Alice's Adventures in Wonderland", ALICE_URL, ALICE_PATH),
    ):
        if cache_path.exists() and cache_path.stat().st_size > 0:
            text = cache_path.read_text(encoding="utf-8")
            print(f"Using cached {label} ({len(text):,} characters).")
        else:
            request = urllib.request.Request(url, headers=headers)
            print(f"Downloading {label} from {url}")
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read()
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("latin-1")
            cache_path.write_text(text, encoding="utf-8")
        if label == "Alice's Adventures in Wonderland":
            start = text.find("*** START OF THE PROJECT GUTENBERG EBOOK")
            end = text.find("*** END OF THE PROJECT GUTENBERG EBOOK")
            content_start = text.find("\n", start) + 1 if start >= 0 else 0
            content_end = end if end >= content_start else len(text)
            text = text[content_start:content_end]
        sources.append(f"\n\n--- {label} ---\n\n{text}")

    combined = "".join(sources)
    CORPUS_PATH.write_text(combined, encoding="utf-8")
    return combined


def tokenize(text):
    return re.findall(r"\n|[A-Za-z]+(?:'[A-Za-z]+)?|[0-9]+|[^\w\s]", text)


class NextWordGPT:
    def __init__(self, tokens, steps=TRAIN_STEPS, seed=42):
        random.seed(seed)
        counts = Counter(tokens)
        frequent = [token for token, _ in counts.most_common(VOCAB_LIMIT - 2)]
        self.id_to_token = ["<UNK>"] + frequent + ["<BOS>"]
        self.token_to_id = {token: i for i, token in enumerate(self.id_to_token)}
        self.unk_id = self.token_to_id["<UNK>"]
        self.bos_id = self.token_to_id["<BOS>"]
        self.vocab_size = len(self.id_to_token)
        self.data = [self.token_to_id.get(token, self.unk_id) for token in tokens]

        def matrix(n_out, n_in, std=0.08):
            return [[Value(random.gauss(0.0, std)) for _ in range(n_in)] for _ in range(n_out)]

        self.state = {
            "wte": matrix(self.vocab_size, N_EMBD),
            "wpe": matrix(BLOCK_SIZE, N_EMBD),
            "lm_head": matrix(self.vocab_size, N_EMBD),
        }
        for layer in range(N_LAYER):
            self.state[f"layer{layer}.attn_wq"] = matrix(N_EMBD, N_EMBD)
            self.state[f"layer{layer}.attn_wk"] = matrix(N_EMBD, N_EMBD)
            self.state[f"layer{layer}.attn_wv"] = matrix(N_EMBD, N_EMBD)
            self.state[f"layer{layer}.attn_wo"] = matrix(N_EMBD, N_EMBD)
            self.state[f"layer{layer}.mlp_fc1"] = matrix(4 * N_EMBD, N_EMBD)
            self.state[f"layer{layer}.mlp_fc2"] = matrix(N_EMBD, 4 * N_EMBD)
        self.params = [p for matrix_ in self.state.values() for row in matrix_ for p in row]
        self.train(steps)

    @staticmethod
    def linear(x, weights):
        return [sum(weight * value for weight, value in zip(row, x)) for row in weights]

    @staticmethod
    def softmax(logits):
        maximum = max(value.data for value in logits)
        exp_values = [(value - maximum).exp() for value in logits]
        total = sum(exp_values)
        return [value / total for value in exp_values]

    @staticmethod
    def rmsnorm(x):
        mean_square = sum(value * value for value in x) / len(x)
        scale = (mean_square + 1e-5) ** -0.5
        return [value * scale for value in x]

    def gpt(self, token_id, position_id, keys, values):
        x = [a + b for a, b in zip(self.state["wte"][token_id], self.state["wpe"][position_id])]
        x = self.rmsnorm(x)
        for layer in range(N_LAYER):
            residual = x
            x = self.rmsnorm(x)
            q = self.linear(x, self.state[f"layer{layer}.attn_wq"])
            k = self.linear(x, self.state[f"layer{layer}.attn_wk"])
            v = self.linear(x, self.state[f"layer{layer}.attn_wv"])
            keys[layer].append(k)
            values[layer].append(v)
            attention = []
            for head in range(N_HEAD):
                start = head * HEAD_DIM
                q_head = q[start : start + HEAD_DIM]
                k_heads = [key[start : start + HEAD_DIM] for key in keys[layer]]
                v_heads = [value[start : start + HEAD_DIM] for value in values[layer]]
                scores = [
                    sum(q_head[j] * k_heads[t][j] for j in range(HEAD_DIM)) / (HEAD_DIM**0.5)
                    for t in range(len(k_heads))
                ]
                weights = self.softmax(scores)
                attention.extend(
                    sum(weights[t] * v_heads[t][j] for t in range(len(v_heads)))
                    for j in range(HEAD_DIM)
                )
            x = self.linear(attention, self.state[f"layer{layer}.attn_wo"])
            x = [a + b for a, b in zip(x, residual)]
            residual = x
            x = self.rmsnorm(x)
            x = self.linear(x, self.state[f"layer{layer}.mlp_fc1"])
            x = [value.relu() for value in x]
            x = self.linear(x, self.state[f"layer{layer}.mlp_fc2"])
            x = [a + b for a, b in zip(x, residual)]
        return self.linear(x, self.state["lm_head"])

    def train(self, steps):
        beta1, beta2, epsilon = 0.85, 0.99, 1e-8
        first_moment = [0.0] * len(self.params)
        second_moment = [0.0] * len(self.params)
        max_start = len(self.data) - BLOCK_SIZE - 1
        for step in range(steps):
            start = random.randrange(max_start)
            sequence = self.data[start : start + BLOCK_SIZE + 1]
            keys = [[] for _ in range(N_LAYER)]
            values = [[] for _ in range(N_LAYER)]
            losses = []
            for position in range(BLOCK_SIZE):
                logits = self.gpt(sequence[position], position, keys, values)
                probabilities = self.softmax(logits)
                losses.append(-probabilities[sequence[position + 1]].log())
            loss = (1.0 / BLOCK_SIZE) * sum(losses)
            loss.backward()

            learning_rate = 0.01 * (1.0 - step / steps)
            for index, parameter in enumerate(self.params):
                first_moment[index] = beta1 * first_moment[index] + (1.0 - beta1) * parameter.grad
                second_moment[index] = beta2 * second_moment[index] + (1.0 - beta2) * parameter.grad**2
                first_hat = first_moment[index] / (1.0 - beta1 ** (step + 1))
                second_hat = second_moment[index] / (1.0 - beta2 ** (step + 1))
                parameter.data -= learning_rate * first_hat / (second_hat**0.5 + epsilon)
                parameter.grad = 0.0

            if step == 0 or (step + 1) % 1000 == 0 or step + 1 == steps:
                print(f"Training step {step + 1:5d}/{steps} | loss {loss.data:.4f}", flush=True)

    def generate(self, prompt, count=40, temperature=0.8):
        prompt_tokens = tokenize(prompt)
        context = [self.token_to_id.get(token, self.unk_id) for token in prompt_tokens]
        generated = []
        for _ in range(count):
            context = context[-BLOCK_SIZE:]
            if not context:
                context = [self.bos_id]
            keys = [[] for _ in range(N_LAYER)]
            values = [[] for _ in range(N_LAYER)]
            logits = None
            for position, token_id in enumerate(context):
                logits = self.gpt(token_id, position, keys, values)
            probabilities = self.softmax([logit / temperature for logit in logits])
            allowed = [i for i in range(self.vocab_size) if i not in (self.unk_id, self.bos_id)]
            next_id = random.choices(allowed, weights=[max(0.0, probabilities[i].data) for i in allowed])[0]
            generated.append(self.id_to_token[next_id])
            context.append(next_id)
        return self.detokenize(generated)

    @staticmethod
    def detokenize(tokens):
        no_space_before = {".", ",", "!", "?", ";", ":", ")", "]", "}"}
        no_space_after = {"(", "[", "{"}
        output = ""
        for token in tokens:
            if token == "\n":
                output = output.rstrip() + "\n"
            elif token in no_space_before:
                output = output.rstrip() + token + " "
            elif output.endswith(tuple(no_space_after)):
                output += token + " "
            else:
                output += token + " "
        return output.strip()

    def save(self, steps):
        serializable = {
            "training_steps": steps,
            "vocab": self.id_to_token,
            "architecture": {
                "n_layer": N_LAYER,
                "n_embd": N_EMBD,
                "n_head": N_HEAD,
                "block_size": BLOCK_SIZE,
            },
            "weights": {
                name: [[value.data for value in row] for row in matrix_]
                for name, matrix_ in self.state.items()
            },
        }
        WEIGHTS_PATH.write_text(json.dumps(serializable), encoding="utf-8")

    @classmethod
    def load_weights(cls, path=WEIGHTS_PATH):
        """Load saved weights without running the training loop again."""
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        architecture = payload.get("architecture", {})
        if architecture.get("block_size") != BLOCK_SIZE:
            raise ValueError("The saved model uses an unsupported context length.")

        model = cls.__new__(cls)
        model.id_to_token = payload["vocab"]
        model.token_to_id = {token: index for index, token in enumerate(model.id_to_token)}
        model.unk_id = model.token_to_id["<UNK>"]
        model.bos_id = model.token_to_id["<BOS>"]
        model.vocab_size = len(model.id_to_token)
        model.data = []
        model.state = {
            name: [[Value(float(weight)) for weight in row] for row in matrix_]
            for name, matrix_ in payload["weights"].items()
        }
        model.params = [p for matrix_ in model.state.values() for row in matrix_ for p in row]
        return model


def main():
    parser = argparse.ArgumentParser(description="Train a tiny word-token next-word Transformer.")
    parser.add_argument("--steps", type=int, default=TRAIN_STEPS, help="training updates (default: 10000)")
    parser.add_argument("--prompt", default="ROMEO:", help="text seed for generated continuation")
    parser.add_argument("--words", type=int, default=40, help="number of word tokens to generate")
    args = parser.parse_args()
    if args.steps < 1 or args.words < 1:
        parser.error("--steps and --words must be positive")

    raw_text = download_corpus()
    tokens = tokenize(raw_text)
    print(f"Loaded expanded corpus: {len(raw_text):,} characters and {len(tokens):,} word/punctuation tokens.")
    model = NextWordGPT(tokens, steps=args.steps)
    model.save(args.steps)
    continuation = model.generate(args.prompt, count=args.words)
    sample = (
        f"Corpus: Tiny Shakespeare + Alice's Adventures in Wonderland\n"
        f"Training steps: {args.steps}\n"
        f"Prompt: {args.prompt}\n\n"
        f"Generated continuation:\n{args.prompt} {continuation}\n"
    )
    SAMPLE_PATH.write_text(sample, encoding="utf-8")
    print("Saved model weights to", WEIGHTS_PATH)
    print("Saved generated sample to", SAMPLE_PATH)
    print("\n" + sample)


if __name__ == "__main__":
    main()
