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
    # ruleid: mlops-python-unsafe-pickle
    pickle.loads(blob)

    # ruleid: mlops-python-unsafe-pickle
    pickle.load(fh)

    # ruleid: mlops-python-unsafe-pickle
    marshal.loads(blob)


def safe_data_format(blob):
    # ok: mlops-python-unsafe-pickle
    json.loads(blob)


def unsafe_yaml(text):
    # ruleid: mlops-python-unsafe-yaml
    yaml.load(text)

    # FullLoader still constructs arbitrary Python objects for some tags.
    # ruleid: mlops-python-unsafe-yaml
    yaml.load(text, Loader=yaml.FullLoader)

    # ruleid: mlops-python-unsafe-yaml
    yaml.unsafe_load(text)


def safe_yaml(text):
    # ok: mlops-python-unsafe-yaml
    yaml.safe_load(text)

    # ok: mlops-python-unsafe-yaml
    yaml.load(text, Loader=yaml.SafeLoader)


def unsafe_model_load(path):
    # ruleid: mlops-python-model-pickle-load
    torch.load(path)

    # ruleid: mlops-python-model-pickle-load
    joblib.load(path)

    # Saying the unsafe part out loud does not make it safe.
    # ruleid: mlops-python-model-pickle-load
    torch.load(path, weights_only=False)


def safer_model_load(path):
    # weights_only=True refuses to unpickle arbitrary objects.
    # ok: mlops-python-model-pickle-load
    torch.load(path, weights_only=True)
