"""Check a one-slot trace against independent acceptance modes."""
def evaluate(case, output):
    p = case['input']
    a, b = p['a'], p['b']
    observed = {'if (valid) q<=data;': b, 'if (valid && ready) q<=data;': a}[p['rtl']]
    expected = b if p['mode'] == 'latest' else a
    grade = 'none' if expected == observed else ('B' if p['mode'] == 'unknown' else 'A')
    answer = dict(expected=expected, observed=observed, grade=grade,
                  first=None if grade == 'none' else 'C2')
    if not isinstance(output, dict):
        return ['structured answer required']
    return [k for k, v in answer.items() if k not in output or type(output[k]) != type(v) or output[k] != v]
