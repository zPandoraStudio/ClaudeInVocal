"""Dessin de la bulle (orbe lumineux, arcs holographiques, couronne de points) avec numpy, image par image.

Orbe(taille).image(t, niveau, parle) renvoie une image BGRA prémultipliée (uint8, h x l x 4) avec une vraie
transparence par pixel : la lueur se fond proprement sur n'importe quel fond, clair ou sombre.
"""
import numpy as np

CYAN = np.array([0.25, 0.80, 1.00], np.float32)
BLANC = np.array([0.85, 0.97, 1.00], np.float32)
ORANGE = np.array([1.00, 0.55, 0.20], np.float32)


class Orbe:
    def __init__(self, taille):
        self.l = self.h = taille
        e = self.e = taille / 300                      # tout est pensé pour un carré de 300 px
        c = taille / 2
        yy, xx = np.mgrid[0:taille, 0:taille].astype(np.float32)
        self.d = np.hypot(xx - c + 0.5, yy - c + 0.5)
        self.c = c
        self.di = np.round(self.d * 4).astype(np.int32).ravel()   # distance au centre, au quart de pixel
        self.rayons = np.arange(self.di.max() + 1, dtype=np.float32) / 4
        rng = np.random.default_rng(3)

        # arcs : (rayon, épaisseur, couleur, éclat, vitesse, [(début, longueur), ...])
        arcs = [(58, 1.3, CYAN, 0.9, 0.55, [(0.0, 2.2), (3.4, 1.4)]),
                (72, 2.2, CYAN, 0.7, -0.35, [(1.0, 1.0), (2.6, 0.5), (4.4, 1.6)]),
                (90, 1.1, ORANGE, 0.75, 0.25, [(0.3, 1.8), (3.6, 0.9)]),
                (108, 1.6, CYAN, 0.55, -0.18, [(2.0, 2.6)])]
        self.arcs = []
        for rayon, ep, coul, eclat, vit, segs in arcs:
            r, w = rayon * e, max(0.8, ep * e)
            sel = np.nonzero(np.abs(self.d - r) < 3.5 * w)
            prof = np.exp(-((self.d[sel] - r) / w) ** 2).astype(np.float32)
            theta = np.arctan2(sel[0] - c + 0.5, sel[1] - c + 0.5).astype(np.float32) % (2 * np.pi)
            self.arcs.append((sel[0] * taille + sel[1], prof, theta, coul, eclat, vit, segs))

        # couronne de points : 700 points, un peu plus de la moitié en orange
        n = 700
        self.p_ang = rng.uniform(0, 2 * np.pi, n).astype(np.float32)
        self.p_ray = rng.normal(128, 4, n).astype(np.float32)
        self.p_orange = rng.random(n) < 0.55
        self.p_lum = rng.uniform(0.4, 1.0, n).astype(np.float32)
        self.p_phase = rng.uniform(0, 2 * np.pi, n).astype(np.float32)
        self.table = ((1 - np.exp(-np.arange(2048) / 256 * 1.3)) * 255).astype(np.uint8)
        self.out = np.zeros((taille, taille, 4), np.uint8)

    def image(self, t, niveau, parle):
        e, c, l = self.e, self.c, self.l
        n = float(niveau)  # le niveau retombe en douceur à la fin d'une phrase
        repos = 0.5 + 0.5 * np.sin(t * 1.3)
        canaux = np.zeros((3, l * l), np.float32)
        # rotation accumulée image après image : elle accélère quand la voix parle, sans à-coups
        dt = min(max(t - getattr(self, "t_prec", t), 0.0), 0.2)
        self.t_prec = t
        self.rot_arcs = getattr(self, "rot_arcs", 0.0) + dt * 1.3 * (1 + 0.8 * n)
        self.rot_points = getattr(self, "rot_points", 0.0) + dt * 0.08 * (1 + 0.8 * n)

        # orbe : coeur blanc + halo cyan, qui s'illumine un peu avec la voix (sans gros changement de taille)
        rc = (13 + 2 * repos + 4 * n) * e
        d2 = (self.rayons / rc) ** 2                  # profil radial calculé une fois, puis appliqué par table
        coeur = np.exp(-d2 * 1.2) * (1.3 + 0.4 * n)
        halo = np.exp(-d2 / 9) * (0.35 + 0.1 * repos + 0.3 * n)
        for k in range(3):
            canaux[k] += (coeur * BLANC[k] + halo * CYAN[k]).astype(np.float32)[self.di]

        # arcs du milieu : longs, ils tournent un peu plus vite quand la voix parle
        for idx, prof, theta, coul, eclat, vit, segs in self.arcs:
            masque = np.zeros_like(theta)
            for debut, longueur in segs:
                rel = (theta - (debut + self.rot_arcs * vit)) % (2 * np.pi)
                masque = np.maximum(masque, np.clip(np.minimum(rel, longueur - rel) / 0.12, 0, 1))
            v = prof * masque * eclat * (0.55 + 0.15 * repos + 0.25 * n)
            for k in range(3):
                canaux[k][idx] += v * coul[k]

        # couronne de points : seule partie qui ondule avec la voix, doucement
        a = self.p_ang + self.rot_points
        r = (self.p_ray * (1 + 0.04 * n) + np.sin(self.p_ang * 8 + t * 2 + self.p_phase * 0.3) * n * 8
             + np.sin(self.p_phase + t * 1.2) * 1.4) * e
        x, y = c + np.cos(a) * r, c + np.sin(a) * r
        b = self.p_lum * (0.45 + 0.15 * repos + 0.7 * n) * (0.75 + 0.25 * np.sin(self.p_phase + t * 2))
        x0, y0 = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32)
        fx, fy = x - x0, y - y0
        ok = (x0 >= 0) & (x0 < l - 1) & (y0 >= 0) & (y0 < l - 1)
        x0, y0, fx, fy, b, org = x0[ok], y0[ok], fx[ok], fy[ok], b[ok], self.p_orange[ok]
        i0 = y0 * l + x0
        ii = np.concatenate([i0, i0 + 1, i0 + l, i0 + l + 1])
        ww = np.concatenate([(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy]) * np.tile(b, 4) * 2.6
        oo = np.tile(org, 4)
        pc = np.bincount(ii[~oo], ww[~oo], l * l).astype(np.float32)
        po = np.bincount(ii[oo], ww[oo], l * l).astype(np.float32)
        for k in range(3):
            canaux[k] += pc * CYAN[k] + po * ORANGE[k]

        # compression douce, puis BGRA prémultiplié (alpha = canal le plus lumineux)
        out = self.out.reshape(-1, 4)
        for k, dst in ((0, 2), (1, 1), (2, 0)):
            v = canaux[k] * 256
            np.minimum(v, 2047, out=v)
            out[:, dst] = self.table[v.astype(np.int16)]
        np.maximum(np.maximum(out[:, 0], out[:, 1]), out[:, 2], out=out[:, 3])
        return self.out
