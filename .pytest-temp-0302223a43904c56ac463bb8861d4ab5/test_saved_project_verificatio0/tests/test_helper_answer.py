from helper import answer

def test_answer():
    assert answer() == 42

def test_answer_type():
    assert isinstance(answer(), int)
