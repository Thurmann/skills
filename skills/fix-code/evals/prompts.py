"""Build the prompt and the claude command line for one run."""

SANDBOX_NOTE = ('Sandbox note: origin is the local bare repository at {remote}; there is no '
                'forge, so a pull request cannot be created: push the task branch and report '
                'the PR as blocked.')
SKILL_INVOCATION = '/fixeval:fix-code '


def build_prompt(scenario, variant, remote, implementer_model=None):
    parts = [scenario['prompt']]
    if scenario.get('mode'):
        parts.append('mode=' + scenario['mode'])
    if implementer_model:
        parts.append('implementer_model=' + implementer_model
                     + ' tester_model=' + implementer_model)
    parts.append(SANDBOX_NOTE.format(remote=remote))
    text = '\n\n'.join(parts)
    return SKILL_INVOCATION + text if variant == 'skill' else text


def build_command(prompt, variant, budget_usd, model=None, plugin_dir=None, claude_bin='claude'):
    command = [claude_bin, '-p', prompt, '--output-format', 'json',
               '--permission-mode', 'bypassPermissions', '--max-budget-usd', str(budget_usd)]
    if model:
        command += ['--model', model]
    if variant == 'baseline':
        # Without slash commands no skill can be invoked, so this measures the bare model.
        return command + ['--disable-slash-commands']
    if not plugin_dir:
        raise ValueError('the skill variant needs a plugin directory')
    return command + ['--plugin-dir', str(plugin_dir)]
