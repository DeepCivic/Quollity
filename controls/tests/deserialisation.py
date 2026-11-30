# Fixtures for controls/rules/deserialisation.yaml
# Derived from DeepCivic/runwAI controls/tests/deserialisation.py at
# d73d92294492607443892cd41351b97ef5832581 (Apache-2.0); rule ids renamed.
#
# Deliberately vulnerable by design: the `ruleid:` cases execute arbitrary code on
# untrusted input. They exist to be caught, never copied, and are excluded from the real
# scan (see the Makefile `scan` target).
#
# Run with: make verify

import json
import marshal
import pickle

import joblib
import torch
import yaml


def unsafe_pickle(blob, fh):
    # ruleid: quollity-python-unsafe-pickle
    pickle.loads(blob)

    # ruleid: quollity-python-unsafe-pickle
    pickle.load(fh)

    # ruleid: quollity-python-unsafe-pickle
    marshal.loads(blob)


def safe_data_format(blob):
    # ok: quollity-python-unsafe-pickle
    json.loads(blob)


def unsafe_yaml(text):
    # ruleid: quollity-python-unsafe-yaml
    yaml.load(text)

    # FullLoader still constructs arbitrary Python objects for some tags.
    # ruleid: quollity-python-unsafe-yaml
    yaml.load(text, Loader=yaml.FullLoader)

    # ruleid: quollity-python-unsafe-yaml
    yaml.unsafe_load(text)


def safe_yaml(text):
    # ok: quollity-python-unsafe-yaml
    yaml.safe_load(text)

    # ok: quollity-python-unsafe-yaml
    yaml.load(text, Loader=yaml.SafeLoader)


def unsafe_model_load(path):
    # ruleid: quollity-python-model-pickle-load
    torch.load(path)

    # ruleid: quollity-python-model-pickle-load
    joblib.load(path)

    # Saying the unsafe part out loud does not make it safe.
    # ruleid: quollity-python-model-pickle-load
    torch.load(path, weights_only=False)


def safer_model_load(path):
    # weights_only=True refuses to unpickle arbitrary objects.
    # ok: quollity-python-model-pickle-load
    torch.load(path, weights_only=True)
