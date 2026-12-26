#!/usr/bin/env python3
"""ENBASE グランドオープン告知リール (1080x1920 / 30fps / H.264 / 22秒)

  python3 build_reel.py            shots.json の素材で ENBASE_reel.mp4 を作る
  python3 build_reel.py --draft    素材が無い区間を無地にして仮編集版を作る
  python3 build_reel.py --text     映像を使わず、文字とロゴだけの版を作る

元の素材は読むだけ。同名の出力があれば _2, _3 ... を付けて保存する。
必要なもの: ffmpeg, Pillow, fonts/ に NotoSansJP_700Bold.ttf と NotoSansJP_500Medium.ttf
(npm の @expo-google-fonts/noto-sans-jp に入っている)
"""
import json, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
W, H, FPS = 1080, 1920, 30
# リールのボタン・投稿文を避ける文字の範囲
LEFT, RIGHT, TOP, BOTTOM = 84, 900, 250, 1480
WHITE, WARM = (255, 255, 255, 255), (236, 214, 184, 255)
BOLD, MED = "NotoSansJP_700Bold.ttf", "NotoSansJP_500Medium.ttf"
PHOTO = {".jpg", ".jpeg", ".png", ".webp"}


def run(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)


def probe(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(p)],
                       check=True, capture_output=True, text=True)
    return json.loads(r.stdout)


def caption(path, items, dim=0, logo=None, scrim=None):
    """items: (文字, サイズ, y, 書体, 色)。範囲からはみ出したら止める。"""
    img = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(img)
    for text, size, y, face, color in items:
        f = ImageFont.truetype(str(HERE / "fonts" / face), size)
        x0, y0, x1, y1 = d.textbbox((LEFT, y), text, font=f)
        if x0 < LEFT - 4 or x1 > RIGHT or y0 < TOP or y1 > BOTTOM:
            sys.exit(f"文字が安全範囲を超えています: {text} {(x0, y0, x1, y1)}")
        d.text((LEFT, y), text, font=f, fill=color)
    if logo:
        src, width, y = logo
        im = Image.open(src).convert("RGBA")
        im = im.crop(im.getbbox())
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        img.alpha_composite(im, (LEFT, y))
    # 明るい映像の上でも読めるよう、柔らかい影を敷く
    a = img.getchannel("A")
    out = Image.new("RGBA", (W, H), (0, 0, 0, dim))
    if scrim:  # (開始y, 終了y, 上の濃さ, 下の濃さ) 上から下へ滑らかに暗くする
        y0, y1, top, low = scrim
        ramp = Image.new("L", (1, H))
        for y in range(H):
            k = min(max((y - y0) / (y1 - y0), 0), 1)
            ramp.putpixel((0, y), round(top + (low - top) * k * k * (3 - 2 * k)))
        out.putalpha(ramp.resize((W, H)))
    for blur, power in ((28, .75), (6, .6)):
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sh.putalpha(a.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * power)))
        out.alpha_composite(sh)
    out.alpha_composite(img)
    out.save(path)


def captions(tmp, text):
    """(PNG, 開始, 終了, フェードイン, フェードアウト)"""
    c = [tmp / f"c{i}.png" for i in range(6)]
    up, dim = (360, 0) if text else (0, 130)  # 文字だけの版は画面中央に寄せる
    low = None if text else (850, 1300, 0, 135)
    sign = None if text else (480, 720, 40, 165)  # アクセス画面は上の看板を暗くしすぎない
    caption(c[0], [("神戸・徳井に、", 84, 1180 - up, BOLD, WHITE), ("床屋とコーヒー。", 84, 1300 - up, BOLD, WHITE)], scrim=low)
    caption(c[1], [("男性専門の理容室。", 84, 1240 - up if text else 1300, BOLD, WHITE)], scrim=low)
    caption(c[2], [("自家焙煎コーヒーを、", 76, 1060 - up // 2, BOLD, WHITE), ("完全セルフで。", 76, 1170 - up // 2, BOLD, WHITE)],
            scrim=None if text else (700, 1100, 0, 135))
    caption(c[3], [("コーヒーだけでも、どうぞ。", 58, 1330 - up // 2, BOLD, WARM)])
    caption(c[4], [
        ("神戸市灘区徳井町4丁目1-15", 56, 700, BOLD, WHITE),
        ("阪神 石屋川駅から徒歩約8分", 50, 880, MED, WHITE),
        ("JR 六甲道駅から徒歩約10分", 50, 980, MED, WHITE),
        ("阪神 新在家駅から徒歩約10分", 50, 1080, MED, WHITE)], scrim=sign)
    caption(c[5], [
        ("1/25(月) OPEN", 104, 820, BOLD, WARM),
        ("理容のご予約受付中", 62, 1060, BOLD, WHITE),
        ("LINE・InstagramのDMから", 54, 1165, MED, WHITE)], dim=dim,
        logo=(HERE.parent / "logo-kiosk.png", 740, 520))
    return [(c[0], 0, 3, 0, .2), (c[1], 3, 7, .3, .3), (c[2], 7, 12, .3, .3),
            (c[3], 9.2, 12, .4, .3), (c[4], 12, 18, .3, .3), (c[5], 18, 22, .3, 0)]


def segment(shot, name, out, draft, plain=None):
    n = round(shot["len"] * FPS)
    enc = ["-frames:v", n, "-r", FPS, "-c:v", "libx264", "-crf", 12, "-preset", "fast", "-pix_fmt", "yuv420p",
           "-c:a", "pcm_s16le", "-ar", 48000, "-ac", 2, "-t", shot["len"], out]
    silence = ["-f", "lavfi", "-t", shot["len"], "-i", "anullsrc=r=48000:cl=stereo"]
    if plain:
        png = out.with_suffix(".png")
        Image.new("RGB", (W, H), plain).save(png)
        return run("-loop", 1, "-framerate", FPS, "-i", png, *silence, "-map", "0:v", "-map", "1:a", *enc)
    if not shot["file"]:
        if not draft:
            sys.exit(f"素材が未指定です: {name}（仮編集版は --draft）")
        im = Image.new("RGB", (W, H), (58, 50, 43))
        d = ImageDraw.Draw(im)
        f = ImageFont.truetype(str(HERE / "fonts" / MED), 36)
        d.text((LEFT, 270), "仮編集・ここに実際の映像が入ります", font=f, fill=(190, 178, 165))
        d.text((LEFT, 325), name, font=f, fill=(190, 178, 165))
        png = out.with_suffix(".png")
        im.save(png)
        return run("-loop", 1, "-framerate", FPS, "-i", png, *silence, "-map", "0:v", "-map", "1:a", *enc)

    src = HERE / "素材" / shot["file"]
    z, fx, fy = shot.get("zoom", 1), shot.get("focus_x", .5), shot.get("focus_y", .5)
    fit = (f"scale={round(W*z/2)*2}:{round(H*z/2)*2}:force_original_aspect_ratio=increase:flags=lanczos,"
           f"crop={W}:{H}:(iw-ow)*{fx}:(ih-oh)*{fy},setsar=1")
    tag = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    if src.suffix.lower() in PHOTO:
        vf = f"{fit},scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{tag}"
        return run("-loop", 1, "-framerate", FPS, "-i", src, *silence, "-map", "0:v", "-map", "1:a", "-vf", vf, *enc)

    info, used = probe(src), shot.get("src_len", shot["len"])
    if shot.get("still"):  # start の1コマを、ごくゆっくり寄りながら見せる
        png = out.with_suffix(".png")
        run("-ss", shot["start"], "-i", src, "-frames:v", 1, "-vf", f"{fit},scale={W*3}:-2:flags=lanczos", png)
        vf = f"zoompan=z='1+0.04*on/{n}':x='iw-iw/zoom':y=0:d={n}:s={W}x{H}:fps={FPS},format=yuv420p,{tag}"
        return run("-i", png, *silence, "-map", "0:v", "-map", "1:a", "-vf", vf, *enc)
    if shot["start"] + used > float(info["format"]["duration"]) + .05:
        sys.exit(f"{shot['file']} は指定した秒数より短いです")
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    vf = f"trim=duration={used},setpts=PTS-STARTPTS,"
    if shot.get("settle"):  # だんだん遅くなり、len の 85% で止まる
        vf += f"setpts='{shot['len']*.85}*(1-pow(1-min(T,{used}-0.001)/{used},0.6))/TB',"
    elif used < shot["len"]:
        vf += f"setpts=PTS*{shot['len']/used},"
    vf += fit
    if used < shot["len"]:  # 引き伸ばした分は中間のコマを補う
        vf += f",minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:vsbmc=1:scd=none"
    vf += f",fps={FPS},tpad=stop_mode=clone:stop_duration=1"
    if v.get("color_transfer") in ("arib-std-b67", "smpte2084"):  # iPhone の HDR を通常の色に変換
        vf += (",zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
               "zscale=t=bt709:m=bt709:r=tv")
    vf += f",format=yuv420p,{tag}"
    keep = shot.get("sound") and any(s["codec_type"] == "audio" for s in info["streams"])
    af = ["-af", f"apad,afade=t=in:d=0.1,afade=t=out:st={shot['len']-.2}:d=0.2"] if keep else []
    run("-ss", shot["start"], "-i", src, *silence, "-map", "0:v:0", "-map", "0:a:0" if keep else "1:a",
        "-vf", vf, *af, *enc)


def main():
    draft, text = "--draft" in sys.argv, "--text" in sys.argv
    sections = json.loads((HERE / "shots.json").read_text())["sections"]
    base = "ENBASE_reel_text" if text else "ENBASE_reel_draft" if draft else "ENBASE_reel"
    out, i = HERE / f"{base}.mp4", 2
    while out.exists():
        out, i = HERE / f"{base}_{i}.mp4", i + 1
    with tempfile.TemporaryDirectory() as t:
        tmp, segs, jobs = Path(t), [], []
        # 文字だけの版の背景色（炭・木・コンクリート）
        plains = [(38, 34, 31), (78, 57, 41), (84, 60, 40), (84, 82, 78), (38, 34, 31)] if text else [None] * 5
        for s, plain in zip(sections, plains):
            if abs(sum(x["len"] for x in s["shots"]) - s["len"]) > .01:
                sys.exit(f"len の合計が区間の長さと違います: {s['name']}")
            for shot in s["shots"]:
                segs.append(tmp / f"s{len(segs)}.mov")
                jobs.append((shot, s["name"], segs[-1], draft, plain))
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda j: segment(*j), jobs))
        total = sum(s["len"] for s in sections)
        (tmp / "list.txt").write_text("".join(f"file '{p}'\n" for p in segs))
        args, fc, last = ["-f", "concat", "-safe", 0, "-i", tmp / "list.txt"], [], "0:v"
        for k, (png, a, b, fi, fo) in enumerate(captions(tmp, text), 1):
            args += ["-loop", 1, "-framerate", FPS, "-t", total, "-i", png]
            fades = "".join([f",fade=in:st={a}:d={fi}:alpha=1" if fi else "",
                             f",fade=out:st={b-fo}:d={fo}:alpha=1" if fo else ""])
            fc.append(f"[{k}:v]format=rgba{fades}[t{k}]")
            fc.append(f"[{last}][t{k}]overlay=enable='gte(t,{a})*lt(t,{b})'[v{k}]")
            last = f"v{k}"
        run(*args, "-filter_complex", ";".join(fc), "-map", f"[{last}]", "-map", "0:a", "-t", total, "-r", FPS,
            "-c:v", "libx264", "-profile:v", "high", "-crf", 17, "-preset", "medium", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out)
    print(out)


main()
