def hitung_diskon(harga, diskon):
    return harga * (1 - diskon)


def test_diskon_demo():
    hasil = hitung_diskon(100, 0.2)
    assert hasil is not None
