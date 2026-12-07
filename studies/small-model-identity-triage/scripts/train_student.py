#!/usr/bin/env python3
"""Listwise student ranker: up to five LinkedIn candidates plus a learned "none" option.

Cleaned, standalone version of the trainer used in the study. Hyperparameters are
the ones the Ettin-150M run used (inherited unchanged from the MiniLM runs).
Input: JSONL in the schema of data/synthetic_sample.jsonl, with `gold_index`
(int, or null when no candidate is the person).

    pip install torch transformers
    python3 scripts/train_student.py --train train.jsonl --dev dev.jsonl \
        --encoder jhu-clsp/ettin-encoder-150m --out run/ --epochs 2 --batch-size 8

GPU strongly recommended: the study run took about four hours on one rented A100
(~37k training people, 2 epochs). This package does not ship weights.

Architecture: each (person, candidate) pair is serialized as two text segments,
encoded jointly (max 256 tokens, longest_first truncation), mean-pooled. A linear
head scores each candidate; a second linear head scores "none" from the mean of the
candidate embeddings. Loss is softmax cross-entropy over [candidates..., none].
"""
import argparse
import json
import random
from pathlib import Path

SEED_FIELDS = ('fullName', 'company', 'role', 'email')
# Field-dropout masks over SEED_FIELDS (bit i keeps field i) and their sampling weights.
# Weights mirror how often each combination of seed fields was present in real imports.
MASKS = (1, 3, 5, 7, 9, 15)
MASK_WEIGHTS = (509, 43, 427, 3944, 427, 857)
MAX_TOKENS = 256


def read_jsonl(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def serialize(person, candidate):
    def field(name, value):
        return '[COL] ' + name + ' [VAL] ' + (value or '')[:4000]
    seed = person['seed']
    email = seed.get('email') or ''
    domain = email.rsplit('@', 1)[1] if '@' in email else ''  # only the domain reaches the model
    left = ' '.join(field(n, v) for n, v in (('name', seed.get('fullName')), ('title', seed.get('role')),
                                             ('company', seed.get('company')), ('email_domain', domain)))
    right = ' '.join(field(n, candidate.get(k)) for n, k in (('name', 'fullName'), ('headline', 'headline'),
                                                             ('summary', 'summary')))
    return left, right


def augment(person, rng, dropout):
    """Randomly hide seed fields and shuffle candidate order, keeping the label aligned."""
    seed = dict(person['seed'])
    if rng.random() < dropout:
        mask = rng.choices(MASKS, weights=MASK_WEIGHTS)[0]
        for bit, key in enumerate(SEED_FIELDS):
            if not mask & (1 << bit):
                seed.pop(key, None)
    order = list(range(len(person['candidates'])))
    rng.shuffle(order)
    y = person['gold_index']
    return {'seed': seed, 'candidates': [person['candidates'][i] for i in order],
            'gold_index': order.index(y) if y is not None else None}


def make_model(encoder_name):
    import torch
    from transformers import AutoModel

    class Student(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = AutoModel.from_pretrained(encoder_name)
            hidden = self.encoder.config.hidden_size
            self.head = torch.nn.Linear(hidden, 1)
            self.none_head = torch.nn.Linear(hidden, 1)

        def forward(self, counts, **tokens):
            states = self.encoder(**tokens).last_hidden_state
            mask = tokens['attention_mask'].unsqueeze(-1).to(states.dtype)
            emb = (states * mask).sum(1) / mask.sum(1).clamp(min=1)
            # Ragged shortlists: no padding candidate is ever scored.
            return [torch.cat((self.head(h).flatten(), self.none_head(h.mean(0)).reshape(1)))
                    for h in emb.split(counts)]
    return Student()


def pack(tokenizer, people, device):
    pairs = [serialize(p, c) for p in people for c in p['candidates']]
    counts = tuple(len(p['candidates']) for p in people)
    tokens = tokenizer([a for a, _ in pairs], [b for _, b in pairs], padding=True,
                       truncation='longest_first', max_length=MAX_TOKENS, return_tensors='pt')
    return counts, {k: v.to(device) for k, v in tokens.items()}


def listwise_loss(logits, people):
    import torch
    targets = [p['gold_index'] if p['gold_index'] is not None else len(p['candidates']) for p in people]
    return torch.stack([torch.nn.functional.cross_entropy(v.unsqueeze(0), torch.tensor([t], device=v.device))
                        for v, t in zip(logits, targets)]).mean()


def predict(model, tokenizer, people, batch_size, device):
    """Softmax over [candidates..., none] per person. Empty shortlists are never sent."""
    import torch
    model.eval()
    out = []
    with torch.inference_mode():
        for i in range(0, len(people), batch_size):
            batch = people[i:i + batch_size]
            counts, tokens = pack(tokenizer, batch, device)
            out += [torch.softmax(v, 0).tolist() for v in model(counts, **tokens)]
    return out


def dev_nll(probs, people):
    import math
    return -sum(math.log(max(p[x['gold_index'] if x['gold_index'] is not None else len(x['candidates'])], 1e-15))
                for p, x in zip(probs, people)) / len(people)


def main():
    import torch
    from transformers import AutoTokenizer
    ap = argparse.ArgumentParser()
    ap.add_argument('--train', required=True)
    ap.add_argument('--dev', required=True)
    ap.add_argument('--encoder', default='jhu-clsp/ettin-encoder-150m')
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--epochs', type=int, default=2)
    ap.add_argument('--batch-size', type=int, default=8)
    ap.add_argument('--dropout', type=float, default=0.15)
    ap.add_argument('--seed', type=int, default=1729)
    a = ap.parse_args()
    torch.manual_seed(a.seed)
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    train = [p for p in read_jsonl(a.train) if p['candidates']]
    dev = [p for p in read_jsonl(a.dev) if p['candidates']]
    tokenizer = AutoTokenizer.from_pretrained(a.encoder)
    model = make_model(a.encoder).to(device)
    opt = torch.optim.AdamW([{'params': model.encoder.parameters(), 'lr': 2e-5},
                             {'params': [*model.head.parameters(), *model.none_head.parameters()], 'lr': 2e-4}],
                            weight_decay=0.01)
    a.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    best = dev_nll(predict(model, tokenizer, dev, 32, device), dev)
    print(json.dumps({'epoch': 0, 'dev_nll': best}))
    for epoch in range(1, a.epochs + 1):
        model.train()
        order = rng.sample(range(len(train)), len(train))
        for i in range(0, len(order), a.batch_size):
            batch = [augment(train[j], rng, a.dropout) for j in order[i:i + a.batch_size]]
            counts, tokens = pack(tokenizer, batch, device)
            loss = listwise_loss(model(counts, **tokens), batch)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
        nll = dev_nll(predict(model, tokenizer, dev, 32, device), dev)
        print(json.dumps({'epoch': epoch, 'dev_nll': nll}))
        if nll >= best:  # stop at the first epoch that does not improve DEV likelihood
            break
        best = nll
        torch.save({'state_dict': model.state_dict(), 'encoder': a.encoder, 'epoch': epoch}, a.out / 'ranker.pt')


if __name__ == '__main__':
    main()
