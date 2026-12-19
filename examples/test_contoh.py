import pytest
from unittest import mock


def hitung_diskon(harga, persen):
    return harga * (1 - persen)


def test_tanpa_assert():
    hitung_diskon(100, 0.2)


def test_trivial():
    hitung_diskon(100, 0.2)
    assert True


def test_cuma_cek_ada():
    r = hitung_diskon(100, 0.2)
    assert r is not None


def test_cuma_cek_tipe():
    r = hitung_diskon(100, 0.2)
    assert isinstance(r, float)


def test_nilai_konkret():
    assert hitung_diskon(100, 0.2) == pytest.approx(80)


def test_exception_umum():
    with pytest.raises(Exception):
        hitung_diskon("a", None)


def test_exception_spesifik():
    with pytest.raises(TypeError):
        hitung_diskon("a", None)


def test_mock_lemah():
    m = mock.Mock()
    m(1)
    m.assert_called_once()


class TestGabungan:
    def test_campuran(self):
        r = hitung_diskon(50, 0.5)
        assert r is not None and r == 25