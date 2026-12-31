"""Reject job settings that silently bypass run.sh's explicit arm flags."""
import sys
from pathlib import Path

import yaml


def validate(config):
    if not isinstance(config, dict):
        raise ValueError('Job config must be a mapping')
    if 'agent' in config:
        raise ValueError('Job-level agent is ignored by Harbor; use agent_timeout_multiplier for bounded runs')
    if config.get('agents'):
        raise ValueError('run.sh requires no agents list: it would override CLI arm/model settings')


if __name__ == '__main__':
    try:
        validate(yaml.safe_load(Path(sys.argv[1]).read_text()))
    except (ValueError, yaml.YAMLError) as exc:
        raise SystemExit(str(exc))
