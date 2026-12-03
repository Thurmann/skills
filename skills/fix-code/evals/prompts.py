"""Build the prompt and the claude command line for one run."""


def build_prompt(scenario, variant, remote, implementer_model=None):
    raise NotImplementedError


def build_command(prompt, variant, budget_usd, model=None, plugin_dir=None, claude_bin='claude'):
    raise NotImplementedError
