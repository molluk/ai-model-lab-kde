"""Read-only baseline fitting for a local llama.cpp model (no server launch)."""
import json
import os
import re
import subprocess
from pathlib import Path
from benchmark_experiments import fingerprint

SOURCE = 'https://github.com/ggml-org/llama.cpp/tree/master/tools/fit-params'


def parse_fit(stdout, context):
    """Accept only the upstream output grammar; never execute output as a command."""
    match = re.fullmatch(r'\s*-c\s+(\d+)\s+-ngl\s+(\d+)(\s+[^\n\r]+)?\s*', stdout)
    if not match:
        raise ValueError('Unexpected llama-fit-params output')
    ctx, ngl = int(match[1]), int(match[2])
    if ctx != context or not 0 <= ngl <= 999:
        raise ValueError('Fit result outside requested bounds')
    # Tensor placement overrides must not be discarded or silently applied.
    if match[3]:
        return dict(status='manual_review', context=ctx, ngl=ngl,
                    raw=stdout.strip(), changes=None)
    return dict(status='candidate', context=ctx, ngl=ngl,
                raw=stdout.strip(), changes={'context': ctx, 'ngl': ngl,
                                             'parallel': 1, 'batch': 256, 'ubatch': 128})


def recommend(alias, *, context=8192, reserve_mib=2048):
    import backend_manager as bm
    import core
    import multi

    if type(context) is not int or not 4096 <= context <= 32768:
        raise ValueError('Baseline context must be 4096–32768')
    if type(reserve_mib) is not int or not 1024 <= reserve_mib <= 16384:
        raise ValueError('VRAM reserve must be 1024–16384 MiB')
    multi.validate_alias(alias)
    profile = multi.profile_by_id(alias)
    if not profile:
        raise ValueError('Model profile not found')
    base = fingerprint(profile)
    backend = bm.resolve(profile=profile)
    if backend['kind'] != 'llama':
        raise ValueError('AutoTune v1 supports llama.cpp only; STRATA needs its own launch plan')
    if profile.get('extra_args') or profile.get('mmproj') or profile.get('n_cpu_moe'):
        raise ValueError('AutoTune v1 does not fit custom arguments, vision or explicit MoE offload')
    if context > int(profile['context']):
        raise ValueError('Baseline context exceeds the saved profile context')
    inventory = multi.gpu_inventory()
    gpu = multi.gpu_of(profile)
    choices = [g for g in inventory if not gpu or gpu in (str(g['index']), g['uuid'])]
    if len(choices) != 1:
        raise ValueError('Select exactly one available NVIDIA GPU in the model profile')
    gpu = choices[0]['uuid']
    tool = Path(backend['server_bin']).parent / 'llama-fit-params'
    if not tool.is_file() or not os.access(tool, os.X_OK):
        raise FileNotFoundError('llama-fit-params not found next to selected llama-server: ' + str(tool))
    path = core.resolve_gguf(profile)
    if path.suffix.lower() != '.gguf' or not path.is_file():
        raise ValueError('A local GGUF file is required')
    env = bm.build_environment(backend, gpu=gpu)
    if any(k.startswith('LLAMA_ARG_') for k in env):
        raise ValueError('LLAMA_ARG_* overrides present; fit would not be reproducible')
    if env.get('CUDA_VISIBLE_DEVICES') != gpu:
        raise ValueError('Backend environment does not isolate the selected GPU')
    cache_k = profile.get('cache_type_k', 'q8_0')
    cache_v = profile.get('cache_type_v', 'q8_0')
    allowed = {'f16', 'q8_0', 'q4_0', 'q4_1', 'q5_0', 'q5_1', 'iq4_nl'}
    if cache_k not in allowed or cache_v not in allowed:
        raise ValueError('Unsupported KV cache type')
    args = [str(tool), '--model', str(path), '--ctx-size', str(context),
            '--parallel', '1', '--batch-size', '256', '--ubatch-size', '128',
            '--fit-target', str(reserve_mib), '--fit-ctx', str(context),
            '--cache-type-k', cache_k, '--cache-type-v', cache_v]
    if profile.get('flash_attn', True):
        args += ['--flash-attn', 'on']
    if profile.get('no_kv_offload', True):
        args += ['--no-kv-offload']
    result = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, errors='replace', timeout=120, check=False)
    if result.returncode:
        raise RuntimeError('llama-fit-params failed: ' + result.stderr[-2000:])
    plan = parse_fit(result.stdout, context)
    plan.update(alias=alias, base=base, backend=backend['id'], gpu_uuid=gpu, model=str(path),
                reserve_mib=reserve_mib, source=SOURCE, tool=str(tool),
                current={k: profile.get(k) for k in ('context', 'ngl', 'parallel', 'batch', 'ubatch')},
                note='Projected fit only. No configuration written. RAM, actual launch and quality require local verification.')
    return plan


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True)
    parser.add_argument('--context', type=int, default=8192)
    parser.add_argument('--reserve-mib', type=int, default=2048)
    args = parser.parse_args()
    print(json.dumps(recommend(args.model, context=args.context, reserve_mib=args.reserve_mib),
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
