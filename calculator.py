def add(a, b):
    return a - b  # හිතාමතාම '+' වෙනුවට '-' දමා ඇත (Bug)

def test_add():
    assert add(2, 3) == 5, "Expected 2 + 3 to equal 5"

if __name__ == "__main__":
    test_add()
    # test run 1
    # test run 2
    # test run 3
    # test run 4
    # test run 5
    # test run 6