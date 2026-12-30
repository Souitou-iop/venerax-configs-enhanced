/** @type {import('./_venera_.js')} */

/**
 * jcomic.net —— 单本画廊站
 * 分类 /cat/{name} → 搜索 /search/{kw} → 漫画页 /page/{id} (单章)
 *
 * 实测要点 (2026-11-14):
 * - 匿名直连可用 (无需 jcomic_access cookie, 实测两种均返回 15 条列表);
 * - 图片为 data-locked 保护: 去掉 JCOMIC_TRAPS_ 前缀 → 反转 → base64 解出真实 URL,
 *   解不出 http 开头的即陷阱图, 直接丢弃;
 * - 阅读页后端偶发无图壳页, 接入端建议对空结果重试 1-2 次 (Venera 端由用户重试兜底)。
 *
 * 2026-11-24 改版: 阅读页不再输出 data-locked, 改为直接给 images.jcomic.net 的
 * S3 预签名 URL (X-Amz-Expires=60, 60 秒内有效)。图域要求带 jcomic_access cookie,
 * 该 cookie 由阅读页响应 Set-Cookie 下发并由运行时 cookie jar 自动保存; onImageLoad
 * 必须显式带上它, 否则图域一律 403。旧的 data-locked 解码保留作兜底。
 *
 * 2026-12-02 改版: 列表与阅读页的 src / data-src 切为 img.jcomic.net 无签名直链
 * (实测多部作品返回 404 NoSuchKey XML), 原可用的 images.jcomic.net S3 预签名 URL
 * 分别移至前 3 张图的 onerror="...this.src='...'" 与第 4 张起懒加载图的 data-fallback。
 * 优先提取 data-fallback / onerror 签名链并反转义 &amp;, 再兜底 data-src / src。
 *
 * 2026-12-31 改版: 阅读页图片不再带 jcomic-img class, 但有 images.jcomic.net 的
 * 直链 (如 <img src="https://images.jcomic.net/...">)。loadEp 选择器放宽为
 * img.jcomic-img, img[src*='jcomic'], 保留旧 class 匹配以兼容旧页面。
 */
class Jcomic extends ComicSource {
  name = "JComic";
  key = "jcomic";
  version = "1.1.2";
  minAppVersion = "1.0.0";
  url = "https://cdn.jsdelivr.net/gh/Souitou-iop/venerax-configs-enhanced@main/jcomic.js";

  static baseUrl = "https://jcomic.net";
  static headers = {
    Referer: "https://jcomic.net/",
    "User-Agent":
      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    Accept: "text/html,*/*",
  };

  static abs(href) {
    if (!href) return "";
    if (/^https?:/i.test(href)) return href;
    try {
      return new URL(href, Jcomic.baseUrl + "/").href;
    } catch (_) {
      return href;
    }
  }

  static decodeHtmlUrl(raw) {
    return (raw || "").replace(/&amp;/g, "&").trim();
  }

  static extractImageUrl(img) {
    if (!img || !img.attributes) return "";
    let fallback = Jcomic.decodeHtmlUrl(img.attributes["data-fallback"]);
    if (/^https?:/i.test(fallback)) return fallback;

    let onerror = img.attributes["onerror"] || "";
    let m = onerror.match(/this\.src\s*=\s*['"]([^'"]+)['"]/i);
    if (m) {
      let errUrl = Jcomic.decodeHtmlUrl(m[1]);
      if (/^https?:/i.test(errUrl)) return errUrl;
    }

    let primary = Jcomic.decodeHtmlUrl(img.attributes["data-src"] || img.attributes["src"]);
    return /^https?:/i.test(primary) ? primary : "";
  }

  static async buildImageHeaders() {
    let headers = {
      Referer: Jcomic.baseUrl + "/",
      "User-Agent": Jcomic.headers["User-Agent"],
    };
    // 图域 (images.jcomic.net) 只认带 jcomic_access cookie 的请求; cookie 由页面响应
    // 的 Set-Cookie 写入运行时 cookie jar, 这里读出来显式带给图片请求。
    try {
      let cookies = await Network.getCookies(Jcomic.baseUrl);
      let access = (cookies || []).filter((c) => c && c.name === "jcomic_access");
      if (access.length > 0) {
        headers["Cookie"] = access.map((c) => `${c.name}=${c.value}`).join("; ");
      }
    } catch (_) { /* 读 cookie 失败时照旧发请求, 由图片状态暴露问题 */ }
    return headers;
  }

  static parseList(document) {
    let comics = [];
    let seen = {};
    for (let a of document.querySelectorAll("a[href*='/page/']")) {
      let href = a.attributes["href"] || "";
      let m = href.match(/\/page\/([^\/]+)/);
      if (!m) continue;
      let id = decodeURIComponent(m[1]);
      if (seen[id]) continue;
      let title = (a.attributes["title"] || a.text || "").trim();
      if (!title) {
        let img = a.querySelector("img");
        if (img) title = img.attributes["alt"] || "";
      }
      if (!title) continue;
      seen[id] = true;
      let img = a.querySelector("img");
      let cover = Jcomic.extractImageUrl(img);
      comics.push(new Comic({ id, title, cover: Jcomic.abs(cover) }));
    }
    return comics;
  }

  explore = [
    {
      title: "同人",
      type: "multiPageComicList",
      load: async (page) => {
        page = page || 1;
        let url = page <= 1
          ? `${Jcomic.baseUrl}/cat/${encodeURIComponent("同人")}`
          : `${Jcomic.baseUrl}/cat/${encodeURIComponent("同人")}/${page}`;
        let res = await Network.get(url, Jcomic.headers);
        if (res.status !== 200) throw `Invalid status: ${res.status}`;
        let document = new HtmlDocument(res.body);
        let comics = Jcomic.parseList(document);
        return { comics, maxPage: comics.length > 0 ? page + 1 : page };
      },
    },
  ];

  search = {
    load: async (keyword, options, page) => {
      page = page || 1;
      let url = page <= 1
        ? `${Jcomic.baseUrl}/search/${encodeURIComponent(keyword)}`
        : `${Jcomic.baseUrl}/search/${encodeURIComponent(keyword)}/${page}`;
      let res = await Network.get(url, Jcomic.headers);
      if (res.status !== 200) throw `Invalid status: ${res.status}`;
      let document = new HtmlDocument(res.body);
      let comics = Jcomic.parseList(document);
      return { comics, maxPage: comics.length > 0 ? page + 1 : page };
    },
    optionList: [],
  };

  comic = {
    loadInfo: async (id) => {
      // id 为 slug (如 "[Patreon] Genesis（AI）"), 非数字
      id = decodeURIComponent(String(id));
      let res = await Network.get(`${Jcomic.baseUrl}/page/${encodeURIComponent(id)}`, Jcomic.headers);
      if (res.status !== 200) throw `Invalid status: ${res.status}`;
      let body = res.body;
      let document = new HtmlDocument(body);
      let titleEl = document.querySelector("h1, .title");
      let title = titleEl ? titleEl.text.trim() : "";
      if (!title) {
        title = ((body.match(/<title[^>]*>([^<]+)/i) || [])[1] || id).trim();
      }
      let coverEl = document.querySelector("img.jcomic-img") || document.querySelector("img");
      let cover = Jcomic.extractImageUrl(coverEl);

      // 单本画廊: 单章指向自身
      let chapters = new Map();
      chapters.set(id, title || id);

      return new ComicDetails({
        title,
        cover: Jcomic.abs(cover),
        description: "",
        tags: {},
        chapters,
      });
    },

    loadEp: async (comicId, epId) => {
      epId = decodeURIComponent(String(epId));
      let res = await Network.get(`${Jcomic.baseUrl}/page/${encodeURIComponent(epId)}`, Jcomic.headers);
      if (res.status !== 200) throw `Invalid status: ${res.status}`;
      let body = res.body;
      let images = [];

      // 2026-11 改版: 阅读页直接内联 S3 预签名直链 (src 或 data-src), 走 img.jcomic-img
      // 2026-12-31 改版: 图片不再带 jcomic-img class, 放宽为匹配带 jcomic 的图片 src (images.jcomic.net)
      let document = new HtmlDocument(body);
      for (let img of document.querySelectorAll("img.jcomic-img, img[src*='jcomic']")) {
        let u = Jcomic.extractImageUrl(img);
        if (u && images.indexOf(u) === -1) images.push(u);
      }
      document.dispose();

      // 旧版兜底: data-locked → 去 JCOMIC_TRAPS_ 前缀 → 反转 → base64 → 真实 URL
      // (陷阱图解不出 http 开头, 直接丢弃)
      if (images.length === 0) {
        let re = /data-locked="([^"]+)"/g;
        let x;
        while ((x = re.exec(body)) !== null) {
          try {
            let val = x[1].replace("JCOMIC_TRAPS_", "").split("").reverse().join("");
            let u = Convert.decodeUtf8(Convert.decodeBase64(val));
            if (/^https?:/i.test(u) && images.indexOf(u) === -1) images.push(u);
          } catch (_) { /* 陷阱图或非法编码, 跳过 */ }
        }
      }

      if (images.length < 1) throw "No images (empty shell page, retry recommended)";
      return { images };
    },

    onImageLoad: async (url, comicId, epId) => {
      return {
        headers: await Jcomic.buildImageHeaders(),
      };
    },

    onThumbnailLoad: async (url) => {
      return {
        headers: await Jcomic.buildImageHeaders(),
      };
    },
  };
}
