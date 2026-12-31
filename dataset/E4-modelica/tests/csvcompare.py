"""Port of the tube comparison of modelica-tools/csv-compare (BSD-3-Clause).

Source ported: https://github.com/modelica-tools/csv-compare at commit 4172b047 (2024-09-27),
files Modelica_ResultCompare/CurveCompare/{TubeSize.cs, Tube.cs, Algorithms/Rectangle.cs} and
the per-signal driver in Modelica_ResultCompare/CsvFile.cs (CompareFiles). That tool is what the
Modelica Association uses to compare a tool's result with the MSL reference results:
`--tolerance 0.002` (its default), legacy base/ratio, default nominal value 1e-3.

Copyright (c) 2013-2024, ESI ITI GmbH and contributors. Redistribution and use in source and
binary forms, with or without modification, are permitted provided that the following conditions
are met: (1) redistributions of source code must retain the above copyright notice, this list of
conditions and the following disclaimer; (2) redistributions in binary form must reproduce the
above copyright notice, this list of conditions and the following disclaimer in the
documentation and/or other materials provided with the distribution; (3) neither the name of the
copyright holder nor the names of its contributors may be used to endorse or promote products
derived from this software without specific prior written permission. THIS SOFTWARE IS PROVIDED
BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES,
INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A
PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA,
OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF
THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

The port is statement-for-statement. Two things a straight Python transcription would get wrong
and that are handled explicitly:
  * C# throws on a negative index; Python silently wraps. `_L` raises instead, so an index the
    original would reject raises here too (TubeFault), never reads the end of the list.
  * Math.Sign throws on NaN. Callers reject non-finite data before it gets here.

What this module does NOT decide (the grader does, see grade.py): csv-compare skips a signal that
is missing from the result file and accepts NaN (every comparison with NaN is false); it also only
checks the result at the result's own time points. The grader therefore requires every signal,
finite values, and the requested output grid before calling `validate`.
"""
import math

TOLERANCE = 0.002            # csv-compare default (--tolerance)
DEFAULT_NOMINAL = 0.001      # CsvFile.cs: defaultNominalValue (MSL issue #4421)
EPSILON_BASE_X = 1e-12       # TubeSize.SetFormerBaseAndRatio


class TubeFault(RuntimeError):
    """The original program would have thrown here."""


class _L(list):
    """A list whose negative indices raise, like a C# List<double>."""

    def __getitem__(self, i):
        if isinstance(i, int) and (i < 0 or i >= len(self)):
            raise TubeFault(f'index {i} out of range {len(self)}')
        return list.__getitem__(self, i)

    def __setitem__(self, i, v):
        if isinstance(i, int) and (i < 0 or i >= len(self)):
            raise TubeFault(f'index {i} out of range {len(self)}')
        list.__setitem__(self, i, v)


def _sign(v):
    if v != v:
        raise TubeFault('Math.Sign(NaN)')
    return 1 if v > 0 else (-1 if v < 0 else 0)


def tube_size(rx, ry, value=TOLERANCE, nominal=DEFAULT_NOMINAL):
    """TubeSize(reference, nominal, formerBaseAndRatio=true).Calculate(value, Axes.X, Relative)."""
    base_x = max(max(max(rx) - min(rx), abs(min(rx))), EPSILON_BASE_X)
    base_y = max(max(max(ry) - min(ry), abs(min(ry))), nominal)
    ratio = base_y / base_x
    if not ratio > 0:
        raise TubeFault('tube size not successful (ratio <= 0)')
    if value < 0 or value > 1:
        raise TubeFault('relative value out of range')
    if not base_x > 0:
        raise TubeFault('tube size not successful (baseX <= 0)')
    sx = value * base_x
    sy = ratio * sx
    return sx, sy


def _corners(RX, RY, sx, sy, lower):
    """Rectangle.CalculateLower / CalculateUpper, step 1 (corner points)."""
    n = len(RX)
    PX, PY = _L(), _L()
    # in the upper curve every left/right choice and every +sy is mirrored
    dy = -sy if lower else sy
    b = 0
    while b + 1 < n and (RX[b] - RX[b + 1] == 0) and (RY[b] - RY[b + 1] == 0):
        b += 1
    PX.append(RX[b] - sx)
    PY.append(RY[b] + dy)
    if b + 1 < n:
        s0 = _sign(RY[b + 1] - RY[b])
        if RX[b + 1] != RX[b]:
            m0 = (RY[b + 1] - RY[b]) / (RX[b + 1] - RX[b])
        else:
            m0 = math.inf if s0 > 0 else -math.inf
        if (lower and s0 == 1) or (not lower and s0 == -1):
            PX.append(RX[b] + sx)
            PY.append(RY[b] + dy)
        for i in range(b + 1, n - 1):
            if (RX[i] - RX[i + 1] == 0) and (RY[i] - RY[i + 1] == 0):
                continue
            s1 = _sign(RY[i + 1] - RY[i])
            if RX[i + 1] - RX[i] != 0:
                m1 = (RY[i + 1] - RY[i]) / (RX[i + 1] - RX[i])
            else:
                m1 = math.inf if s1 > 0 else -math.inf
            if not (m0 == m1):
                if lower:
                    if (s0 != -1) and (s1 != -1):
                        PX.append(RX[i] + sx); PY.append(RY[i] + dy)
                    elif (s0 != 1) and (s1 != 1):
                        PX.append(RX[i] - sx); PY.append(RY[i] + dy)
                    elif (s0 == -1) and (s1 == 1):
                        PX.append(RX[i] - sx); PY.append(RY[i] + dy)
                        PX.append(RX[i] + sx); PY.append(RY[i] + dy)
                    elif (s0 == 1) and (s1 == -1):
                        PX.append(RX[i] + sx); PY.append(RY[i] + dy)
                        PX.append(RX[i] - sx); PY.append(RY[i] + dy)
                else:
                    if (s0 != -1) and (s1 != -1):
                        PX.append(RX[i] - sx); PY.append(RY[i] + dy)
                    elif (s0 != 1) and (s1 != 1):
                        PX.append(RX[i] + sx); PY.append(RY[i] + dy)
                    elif (s0 == 1) and (s1 == -1):
                        PX.append(RX[i] - sx); PY.append(RY[i] + dy)
                        PX.append(RX[i] + sx); PY.append(RY[i] + dy)
                    elif (s0 == -1) and (s1 == 1):
                        PX.append(RX[i] + sx); PY.append(RY[i] + dy)
                        PX.append(RX[i] - sx); PY.append(RY[i] + dy)
                last = len(PY) - 1
                if RY[i + 1] + dy == PY[last]:
                    if s0 * s1 == -1 and PY[last - 2] == PY[last]:
                        del PX[last]; del PY[last]
                        del PX[last - 1]; del PY[last - 1]
                    elif s0 * s1 != -1 and PY[last - 1] == PY[last]:
                        del PX[last]; del PY[last]
            s0 = s1
            m0 = m1
        if (lower and s0 == -1) or (not lower and s0 == 1):
            PX.append(RX[n - 1] - sx)
            PY.append(RY[n - 1] + dy)
    PX.append(RX[n - 1] + sx)
    PY.append(RY[n - 1] + dy)
    return PX, PY


def _remove_loop(X, Y, lower):
    """Rectangle.RemoveLoop, verbatim control flow."""
    j = 1
    count_loops = 0
    while j < len(X) - 2:
        if X[j + 1] < X[j]:
            count_loops += 1
            add_point = True
            ix = 0.0
            iy = 0.0
            i = j
            i_previous = i
            while X[j + 1] < X[i - 1]:
                i -= 1
            k_max = j + 1
            while X[k_max] < X[j] and k_max < len(Y) - 1:
                k_max += 1
            k = j + 1
            y = Y[i - 1]
            while ((lower and y < Y[k]) or (not lower and Y[k] < y)) and k < k_max:
                i_previous = i
                k += 1
                while ((X[i] < X[k]
                        or (lower and X[i] == X[k] and Y[i] < Y[k]
                            and not (k + 1 < len(X) and X[k] == X[k + 1] and Y[k + 1] < Y[k]))
                        or (not lower and X[i] == X[k] and Y[i] > Y[k]
                            and not (k + 1 < len(X) and X[k] == X[k + 1] and Y[k + 1] > Y[k])))
                       and i < j):
                    i += 1
                if X[i] - X[i - 1] != 0:
                    y = (Y[i] - Y[i - 1]) / (X[i] - X[i - 1]) * (X[k] - X[i - 1]) + Y[i - 1]
                else:
                    y = Y[i]
            if i_previous > 1:
                i = i_previous - 1
            else:
                i = i_previous
            if X[k] != X[k - 1]:
                y = (Y[k] - Y[k - 1]) / (X[k] - X[k - 1]) * (X[i] - X[k - 1]) + Y[k - 1]
            while ((X[k] != X[k - 1] and ((lower and Y[i] < y) or (not lower and y < Y[i])))
                   or (X[k] == X[k - 1] and X[i] < X[k])):
                i += 1
                if X[k] != X[k - 1]:
                    y = (Y[k] - Y[k - 1]) / (X[k] - X[k - 1]) * (X[i] - X[k - 1]) + Y[k - 1]
            if X[i] == X[i - 1] and X[k] == X[k - 1]:
                add_point = False
            elif X[i] == X[i - 1]:
                ix = X[i]
                iy = Y[k - 1] + ((X[i] - X[k - 1]) * (Y[k] - Y[k - 1])) / (X[k] - X[k - 1])
            elif X[k] == X[k - 1]:
                ix = X[k]
                iy = Y[i - 1] + ((X[k] - X[i - 1]) * (Y[i] - Y[i - 1])) / (X[i] - X[i - 1])
            else:
                a1 = (Y[i] - Y[i - 1]) / (X[i] - X[i - 1])
                a2 = (Y[k] - Y[k - 1]) / (X[k] - X[k - 1])
                if a1 != a2:
                    ix = (a1 * X[i - 1] - a2 * X[k - 1] - Y[i - 1] + Y[k - 1]) / (a1 - a2)
                    if abs(a1) > abs(a2):
                        iy = a2 * (ix - X[k - 1]) + Y[k - 1]
                    else:
                        iy = a1 * (ix - X[i - 1]) + Y[i - 1]
                else:
                    add_point = False
            count = k - i
            if i < 0 or count < 0 or i + count > len(X):
                raise TubeFault('RemoveRange out of range')
            del X[i:i + count]
            del Y[i:i + count]
            if add_point and (X[i] != ix or Y[i] != iy):
                X.insert(i, ix)
                Y.insert(i, iy)
            j = i
            if X[i - 1] == X[i] and Y[i - 1] == Y[i]:
                del X[i]
                del Y[i]
                j = i - 1
        j += 1
    return count_loops


def _fix_boundaries(X, Y, RX, RY):
    while len(X) > 0 and X[0] < RX[0]:
        if len(X) > 1 and X[1] >= RX[0]:
            Y[0] = Y[0] + (Y[1] - Y[0]) * (RX[0] - X[0]) / (X[1] - X[0])
            X[0] = RX[0]
        else:
            del X[0]
            del Y[0]
    n = len(RX)
    while len(X) > 0 and X[len(X) - 1] > RX[n - 1]:
        if len(X) > 1 and X[len(X) - 2] <= RX[n - 1]:
            Y[len(Y) - 1] = Y[len(Y) - 1] - (Y[len(Y) - 1] - Y[len(Y) - 2]) * (X[len(X) - 1] - RX[n - 1]) / (X[len(X) - 1] - X[len(X) - 2])
            X[len(X) - 1] = RX[n - 1]
        else:
            del X[len(X) - 1]
            del Y[len(Y) - 1]


def tube(rx, ry, value=TOLERANCE):
    """Rectangle.Calculate: returns (lowerX, lowerY, upperX, upperY)."""
    RX, RY = [float(v) for v in rx], [float(v) for v in ry]
    if len(RX) == 0 or len(RX) != len(RY):
        raise TubeFault('reference curve import not successful')
    sx, sy = tube_size(RX, RY, value)
    LX, LY = _corners(RX, RY, sx, sy, True)
    _remove_loop(LX, LY, True)
    _fix_boundaries(LX, LY, RX, RY)
    UX, UY = _corners(RX, RY, sx, sy, False)
    _remove_loop(UX, UY, False)
    _fix_boundaries(UX, UY, RX, RY)
    if not LX or not UX:
        raise TubeFault('tube curve import not successful')
    return list(LX), list(LY), list(UX), list(UY)


def _interpolate(src_t, src_v, tgt_t):
    """Tube.InterpolateValues (copied in csv-compare from CsvCompare.Range.CalibrateValues)."""
    if len(src_v) == 0:
        return list(src_v)
    if len(src_t) < 2:
        raise TubeFault('interpolation needs two source points')  # C#: IndexOutOfRange
    out = []
    j = 1
    ns = len(src_t)
    last = src_t[ns - 1]
    for x in tgt_t:
        if x > last:            # prevent extrapolating: the result array is truncated here
            break
        x1 = src_t[j]
        y1 = src_v[j]
        while x1 < x and j + 1 < ns and j + 1 < len(src_v):
            j += 1
            x1 = src_t[j]
            y1 = src_v[j]
        x0 = src_t[j - 1]
        y0 = src_v[j - 1]
        if ((x1 - x0) * (x - x0)) != 0:
            out.append(y0 + (((y1 - y0) / (x1 - x0)) * (x - x0)))
        else:
            out.append(y0)
    return out


def validate(tube_curves, tx, ty):
    """Tube.Validate + Tube.Compare. Returns the number of test points outside the tube."""
    LX, LY, UX, UY = tube_curves
    n = min(len(tx), len(ty))          # Curve(): the longer array is trimmed
    tx, ty = list(tx[:n]), list(ty[:n])
    if n == 0:
        raise TubeFault('test curve import not successful')
    lo = _interpolate(LX, LY, tx)
    hi = _interpolate(UX, UY, tx)
    errors = 0
    for i in range(min(len(ty), len(hi), len(lo))):
        if ty[i] < lo[i] or ty[i] > hi[i]:
            errors += 1
    return errors


def compare_signal(rx, ry, tx, ty, value=TOLERANCE):
    """True iff the test curve lies inside the reference tube (csv-compare 'valid')."""
    return validate(tube(rx, ry, value), tx, ty) == 0
