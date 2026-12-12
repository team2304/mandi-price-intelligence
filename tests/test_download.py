from download_data import verify_file


def test_verify_file(tmp_path):
    p = tmp_path / "f.csv"
    p.write_bytes(b"abc")
    good = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert verify_file(p, 3, good) and not verify_file(p, 4, good) and not verify_file(p, 3, "0" * 64)
