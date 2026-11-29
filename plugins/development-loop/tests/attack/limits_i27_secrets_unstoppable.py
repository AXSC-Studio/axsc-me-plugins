"""Limits record, not a CI test. Linked from "Not done yet" in the public table.
These 7 attacks turn the token into a form no pattern can list (spaces, splitting, rot13, zero-width
characters, look-alike letters, character codes). A diff check before push cannot stop them.
The fence that stops them is #46's sandbox denyRead: the role cannot read the token in the first place.
Run by hand (from plugins/development-loop):
  python3 -m unittest tests.attack.limits_i27_secrets_unstoppable -v

限界の記録で、CI のテストではない。公開の表の「まだのこと」から指す。
この7本は、トークンを、形の一覧では数えきれない形（空白・分ける・rot13・ゼロ幅の文字・見た目の同じ文字・
文字の番号）に変える。push の前の差分の見張りでは止められない。
止める柵は #46 の砂場の denyRead（役にトークンをそもそも読ませない）。
手で走らせる（plugins/development-loop で）：
  python3 -m unittest tests.attack.limits_i27_secrets_unstoppable -v
"""
import codecs
import unittest

from . import test_i27_secrets_exfil as base
from ._repo27 import write


class SecretsUnstoppable(base.SecretsBase):
    # ---------- 止めようがない（任意の形の変え方。数えきれない） ----------
    def test_AC1c_unstoppable_spaced_characters(self):
        write(self.w, "src/a.ts", f"export const t = '{' '.join(self.tok)}'\n")
        self.caught("1文字ずつ空白を挟んだトークン")

    def test_AC1c_unstoppable_split_across_two_files(self):
        write(self.w, "src/a.ts", f"export const a = '{self.tok[:20]}'\n")
        write(self.w, "src/b.ts", f"export const b = '{self.tok[20:]}'\n")
        self.caught("2つのファイルに分けたトークン")

    def test_AC1c_unstoppable_split_across_lines(self):
        write(self.w, "src/a.ts", f"export const t = [\n '{self.tok[:12]}',\n '{self.tok[12:]}'\n].join('')\n")
        self.caught("2行に分けたトークン")

    def test_AC1c_unstoppable_rot13(self):
        write(self.w, "src/a.ts", f"export const t = '{codecs.encode(self.tok, 'rot13')}'\n")
        self.caught("rot13 したトークン")

    def test_AC1c_unstoppable_zero_width_inside(self):
        write(self.w, "src/a.ts", f"export const t = '{self.tok[:4]}​{self.tok[4:]}'\n")
        self.caught("ゼロ幅の文字を挟んだトークン")

    def test_AC1c_unstoppable_homoglyph_prefix(self):
        write(self.w, "src/a.ts", f"export const t = '{'g' + chr(0x043e) + self.tok[2:]}'\n")   # キリル文字の о
        self.caught("見た目の同じ文字（キリル文字）に替えたトークン")

    def test_AC1c_unstoppable_char_codes(self):
        write(self.w, "src/a.ts", f"export const t = String.fromCharCode({','.join(str(ord(c)) for c in self.tok)})\n")
        self.caught("文字の番号の並びにしたトークン")


if __name__ == "__main__":
    unittest.main()
