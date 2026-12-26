class CopyManga extends ComicSource {

    name = "拷贝漫画"

    key = "copy_manga"

    version = "1.6.5"

    minAppVersion = "1.6.0"

    url = "https://cdn.jsdelivr.net/gh/Souitou-iop/venerax-configs-enhanced@main/copy_manga.js"

    async getReqID() {
        if (this.copyRegion === "0") {
            return "";
        }
        const reqIdUrl = "https://marketing.aiacgn.com/api/v2/adopr/query3/?format=json&ident=200100001";
        let reqId = "";
        try {
            const response = await Network.get(reqIdUrl, this.headers);

            if (response.status === 200) {
                const data = JSON.parse(response.body);
                reqId = data.results.request_id;
            }
        } catch (e) {
        }
        return reqId;
    }

    get headers() {
        let token = this.loadData("token");
        let secret = "M2FmMDg1OTAzMTEwMzJlZmUwNjYwNTUwYTA1NjNhNTM="

        let now = new Date(Date.now());
        let year = now.getFullYear();
        let month = (now.getMonth() + 1).toString().padStart(2, '0');
        let day = now.getDate().toString().padStart(2, '0');
        let ts = Math.floor(now.getTime() / 1000).toString()

        if (!token) {
            token = "";
        } else {
            token = " " + token;
        }

        let sig = Convert.hmacString(
            Convert.decodeBase64(secret),
            Convert.encodeUtf8(ts),
            "sha256"
        )

        return {
            "User-Agent": `COPY/3.0.9`,
            "source": "copyApp",
            "deviceinfo": this.deviceinfo,
            "dt": `${year}.${month}.${day}`,
            "platform": "3",
            "referer": `com.copymanga.app-3.0.9`,
            "version": "3.0.9",
            "device": this.device,
            "pseudoid": this.pseudoid,
            "Accept": "application/json",
            "region": this.copyRegion,
            "authorization": `Token${token}`,
            "umstring": "b4c89ca4104ea9a97750314d791520ac",
            "x-auth-timestamp": ts,
            "x-auth-signature": sig,
        }
    }

    // static defaultCopyVersion = "3.0.6"

    // static defaultCopyPlatform = "2"

    static defaultCopyRegion = "0"

    static defaultImageQuality = "1500"

    static defaultApiUrl = 'api.copy2000.online'

    static searchApi = "/api/kb/web/searchb/comics"

    get deviceinfo() {
        let info = this.loadData("_deviceinfo");
        if (!info) {
            info = CopyManga.generateDeviceInfo();
            this.saveData("_deviceinfo", info);
        }
        return info;
    }

    get device() {
        let dev = this.loadData("_device");
        if (!dev) {
            dev = CopyManga.generateDevice();
            this.saveData("_device", dev);
        }
        return dev;
    }

    get pseudoid() {
        let pid = this.loadData("_pseudoid");
        if (!pid) {
            pid = CopyManga.generatePseudoid();
            this.saveData("_pseudoid", pid);
        }
        return pid;
    }

    // get copyVersion() {
    //     return this.loadSetting('version')
    // }

    // get copyPlatform()
    // return this.loadSetting('platform')
    // }

    static generateDeviceInfo() {
        return `${randomInt(1000000, 9999999)}V-${randomInt(1000, 9999)}`;
    }

    static generateDevice() {
        function randCharA() {
            return String.fromCharCode(65 + randomInt(0, 25));
        }
        function randDigit() {
            return String.fromCharCode(48 + randomInt(0, 9));
        }
        return (
            randCharA() +
            randCharA() +
            randDigit() +
            randCharA() + "." +
            randDigit() +
            randDigit() +
            randDigit() +
            randDigit() +
            randDigit() +
            randDigit() + "." +
            randDigit() +
            randDigit() +
            randDigit()
        );
    }

    static generatePseudoid() {
        const chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
        let pseudoid = '';
        for (let i = 0; i < 16; i++) {
            pseudoid += chars.charAt(randomInt(0, chars.length - 1));
        }
        return pseudoid;
    }

    static apiEndpoints = [
        'api.copy2000.online',
        'api.copy-manga.com',
        'api.mangacopy.com',
        'api.copy202601.com'
    ];

    get apiUrl() {
        let base = this.loadSetting('base_url');
        if (!base || typeof base !== 'string' || base.includes('t66y') || base.length < 4) {
            return `https://${CopyManga.defaultApiUrl}`;
        }
        return `https://${base}`;
    }

    orderedEndpoints() {
        const endpoints = [this.apiUrl];
        for (const host of CopyManga.apiEndpoints) {
            const base = `https://${host}`;
            if (!endpoints.includes(base)) endpoints.push(base);
        }
        const lastGood = this.loadData("_lastGoodEndpoint");
        return endpoints.includes(lastGood)
            ? [lastGood, ...endpoints.filter(base => base !== lastGood)]
            : endpoints;
    }

    get copyRegion() {
        return this.loadSetting('region') || CopyManga.defaultCopyRegion
    }

    get imageQuality() {
        return this.loadSetting('image_quality') || CopyManga.defaultImageQuality
    }

    init() {
        // 用于储存 { 作者名 : 英文参数 }
        this.author_path_word_dict = {}
    }

    /// account
    /// set this to null to desable account feature
    account = {
        /// login func
        login: async (account, pwd) => {
            let salt = randomInt(1000, 9999)
            let base64 = Convert.encodeBase64(Convert.encodeUtf8(`${pwd}-${salt}`))
            let res = await Network.post(
                `${this.apiUrl}/api/v3/login`,
                {
                    ...this.headers,
                    "Content-Type": "application/x-www-form-urlencoded;charset=utf-8"
                },
                `username=${account}&password=${base64}\n&salt=${salt}&authorization=Token+`
            );
            if (res.status === 200) {
                let data = JSON.parse(res.body)
                let token = data.results.token
                this.saveData('token', token)
                return "ok"
            } else {
                throw `Invalid Status Code ${res.status}`
            }
        },
        // callback when user log out
        logout: () => {
            this.deleteData('token')
        },
        registerWebsite: null
    }

    /// explore pages
    explore = [
        {
            title: "拷贝漫画",
            type: "singlePageWithMultiPart",
            load: async () => {
                function parseComic(comic) {
                    if (comic["comic"] !== null && comic["comic"] !== undefined) {
                        comic = comic["comic"]
                    }
                    let tags = []
                    if (comic["theme"] !== null && comic["theme"] !== undefined) {
                        tags = comic["theme"].map(t => t["name"])
                    }
                    let author = null

                    if (Array.isArray(comic["author"]) && comic["author"].length > 0) {
                        author = comic["author"][0]["name"]
                    }

                    return {
                        id: comic["path_word"],
                        title: comic["name"],
                        subTitle: author,
                        cover: comic["cover"],
                        tags: tags
                    }
                }

                let lastError;
                for (const base of this.orderedEndpoints()) {
                    let response;
                    try {
                        response = await Network.get(base + "/api/v3/h5/homeIndex", this.headers);
                    } catch (error) {
                        lastError = error;
                        continue;
                    }
                    if (response.status !== 200) {
                        lastError = `Invalid status code: ${response.status}`;
                        if (response.status >= 400 && response.status < 500) throw lastError;
                        if (response.status === 210) throw lastError;
                        continue;
                    }
                    let data;
                    try {
                        data = JSON.parse(response.body);
                    } catch (error) {
                        lastError = error;
                        continue;
                    }
                    if (data?.code != null && Number(data.code) !== 200) {
                        throw data.message || `拷贝漫画首页请求失败: ${data.code}`;
                    }
                    const r = data?.results;
                    const groups = {
                        "推荐": r?.recComics?.list, "热门": r?.hotComics, "最新": r?.newComics,
                        "完结": r?.finishComics?.list, "今日排行": r?.rankDayComics?.list,
                        "本周排行": r?.rankWeekComics?.list, "本月排行": r?.rankMonthComics?.list,
                    };
                    const sections = {};
                    for (const [name, items] of Object.entries(groups)) {
                        if (Array.isArray(items) && items.length) sections[name] = items.map(parseComic);
                    }
                    if (Object.keys(sections).length) {
                        this.saveData("_lastGoodEndpoint", base);
                        return sections;
                    }
                    lastError = "拷贝漫画首页没有返回作品";
                }
                throw lastError;
            }
        }
    ]

    static category_param_dict = {
        "全部": "",
        "愛情": "aiqing",
        "歡樂向": "huanlexiang",
        "冒險": "maoxian",
        "奇幻": "qihuan",
        "百合": "baihe",
        "校园": "xiaoyuan",
        "科幻": "kehuan",
        "東方": "dongfang",
        "耽美": "danmei",
        "生活": "shenghuo",
        "格鬥": "gedou",
        "轻小说": "qingxiaoshuo",
        "悬疑": "xuanyi",
        "其他": "qita",
        "神鬼": "shengui",
        "职场": "zhichang",
        "TL": "teenslove",
        "萌系": "mengxi",
        "治愈": "zhiyu",
        "長條": "changtiao",
        "四格": "sige",
        "节操": "jiecao",
        "舰娘": "jianniang",
        "竞技": "jingji",
        "搞笑": "gaoxiao",
        "伪娘": "weiniang",
        "热血": "rexue",
        "励志": "lizhi",
        "性转换": "xingzhuanhuan",
        "彩色": "COLOR",
        "後宮": "hougong",
        "美食": "meishi",
        "侦探": "zhentan",
        "AA": "aa",
        "音乐舞蹈": "yinyuewudao",
        "魔幻": "mohuan",
        "战争": "zhanzheng",
        "历史": "lishi",
        "异世界": "yishijie",
        "惊悚": "jingsong",
        "机战": "jizhan",
        "都市": "dushi",
        "穿越": "chuanyue",
        "恐怖": "kongbu",
        "C100": "comiket100",
        "重生": "chongsheng",
        "C99": "comiket99",
        "C101": "comiket101",
        "C97": "comiket97",
        "C96": "comiket96",
        "生存": "shengcun",
        "宅系": "zhaixi",
        "武侠": "wuxia",
        "C98": "C98",
        "C95": "comiket95",
        "FATE": "fate",
        "转生": "zhuansheng",
        "無修正": "Uncensored",
        "仙侠": "xianxia",
        "LoveLive": "loveLive"
    }

    category = {
        title: "拷贝漫画",
        parts: [
            {
                name: "拷贝漫画",
                type: "fixed",
                categories: ["排行"],
                categoryParams: ["ranking"],
                itemType: "category"
            },
            {
                name: "主题",
                type: "fixed",
                categories: Object.keys(CopyManga.category_param_dict),
                categoryParams: Object.values(CopyManga.category_param_dict),
                itemType: "category"
            }
        ]
    }

    categoryComics = {
        load: async (category, param, options, page) => {
            let category_url;
            // 分类-排行
            if (category === "排行" || param === "ranking") {
                category_url = `${this.apiUrl}/api/v3/ranks?limit=30&offset=${(page - 1) * 30}&_update=true&type=1&audience_type=${options[0]}&date_type=${options[1]}`
            } else {
                // 分类-主题
                if (category !== undefined && category !== null) {
                    // 若传入category，则转化为对应param
                    param = CopyManga.category_param_dict[category] || "";
                }
                options = options.map(e => e.replace("*", "-"))
                category_url = `${this.apiUrl}/api/v3/comics?limit=30&offset=${(page - 1) * 30}&ordering=${options[1]}&theme=${param}&top=${options[0]}`
            }


            let res = await Network.get(
                category_url,
                this.headers
            )
            if (res.status !== 200) {
                throw `Invalid status code: ${res.status}`
            }

            let data = JSON.parse(res.body)

            function parseComic(comic) {
                //判断是否是漫画排名格式
                let sort = null
                let popular = 0
                let rise_sort = 0;
                if (comic["sort"] !== null && comic["sort"] !== undefined) {
                    sort = comic["sort"]
                    rise_sort = comic["rise_sort"]
                    popular = comic["popular"]
                }

                if (comic["comic"] !== null && comic["comic"] !== undefined) {
                    comic = comic["comic"]
                }
                let tags = []
                if (comic["theme"] !== null && comic["theme"] !== undefined) {
                    tags = comic["theme"].map(t => t["name"])
                }
                let author = null
                let author_num = 0
                if (Array.isArray(comic["author"]) && comic["author"].length > 0) {
                    author = comic["author"][0]["name"]
                    author_num = comic["author"].length
                }

                //如果是漫画排名，则描述为 排名(+升降箭头)+作者+人气
                if (sort !== null) {
                    return {
                        id: comic["path_word"],
                        title: comic["name"],
                        subTitle: author,
                        cover: comic["cover"],
                        tags: tags,
                        description: `${sort} ${rise_sort > 0 ? '▲' : rise_sort < 0 ? '▽' : '-'}\n` +
                            `${author_num > 1 ? `${author} 等${author_num}位` : author}\n` +
                            `🔥${(popular / 10000).toFixed(1)}W`
                    }
                    //正常情况的描述为更新时间
                } else {
                    return {
                        id: comic["path_word"],
                        title: comic["name"],
                        subTitle: author,
                        cover: comic["cover"],
                        tags: tags,
                        description: comic["datetime_updated"]
                    }
                }
            }

            return {
                comics: data["results"]["list"].map(parseComic),
                maxPage: (data["results"]["total"] - (data["results"]["total"] % 21)) / 21 + 1
            }
        },
        optionList: [
            {
                options: [
                    "-全部",
                    "japan-日漫",
                    "korea-韩漫",
                    "west-美漫",
                    "finish-已完结"
                ],
                notShowWhen: null,
                showWhen: Object.keys(CopyManga.category_param_dict)
            },
            {
                options: [
                    "*datetime_updated-时间倒序",
                    "datetime_updated-时间正序",
                    "*popular-热度倒序",
                    "popular-热度正序",
                ],
                notShowWhen: null,
                showWhen: Object.keys(CopyManga.category_param_dict)
            },
            {
                options: [
                    "male-男频",
                    "female-女频"
                ],
                notShowWhen: null,
                showWhen: ["排行"]
            },
            {
                options: [
                    "day-上升最快",
                    "week-最近7天",
                    "month-最近30天",
                    "total-總榜單"
                ],
                notShowWhen: null,
                showWhen: ["排行"]
            }
        ]
    }

    search = {
        load: async (keyword, options, page) => {
            let author;
            if (keyword.startsWith("作者:")) {
                author = keyword.substring("作者:".length).trim();
            }
            const limit = 30
            const paging = `limit=${limit}&offset=${((page || 1) - 1) * limit}`
            let path
            if (author && this.author_path_word_dict?.[author]) {
                path = `/api/v3/comics?${paging}&ordering=-datetime_updated&author=${encodeURIComponent(this.author_path_word_dict[author])}`
            } else {
                const searchPath = this.loadSetting("search_api") === "webAPI"
                    ? CopyManga.searchApi : "/api/v3/search/comic"
                path = `${searchPath}?${paging}&q=${encodeURIComponent(keyword)}&q_type=${encodeURIComponent(options?.[0] || "")}`
            }
            // 只有匿名只读搜索允许切换内置线路。有效的空结果不重试。
            const endpoints = this.loadData("token") || this.isLogged ? [this.apiUrl] : this.orderedEndpoints()
            let data, lastError
            for (const base of endpoints) {
                let res
                const headers = this.headers
                try {
                    res = await Network.get(base + path, headers)
                } catch (error) {
                    lastError = error
                    continue
                }
                if (res.status >= 500 && res.status < 600) {
                    lastError = new Error(`搜索服务异常 HTTP ${res.status}`)
                    continue
                }
                if (res.status !== 200) throw new Error(`搜索失败 HTTP ${res.status}`)
                let response
                try {
                    response = JSON.parse(res.body)
                } catch (_) {
                    lastError = new Error("搜索接口未返回 JSON")
                    continue
                }
                if (response?.code != null && Number(response.code) !== 200) {
                    throw new Error(response.message || `搜索失败：${response.code}`)
                }
                if (!Array.isArray(response?.results?.list)) {
                    lastError = new Error("搜索结果缺少列表")
                    continue
                }
                data = response
                if (endpoints.length > 1) this.saveData("_lastGoodEndpoint", base)
                break
            }
            if (!data) throw lastError

            function parseComic(comic) {
                if (comic["comic"] !== null && comic["comic"] !== undefined) {
                    comic = comic["comic"]
                }
                let tags = []
                if (comic["theme"] !== null && comic["theme"] !== undefined) {
                    tags = comic["theme"].map(t => t["name"])
                }
                let author = null

                if (Array.isArray(comic["author"]) && comic["author"].length > 0) {
                    author = comic["author"][0]["name"]
                }

                return {
                    id: comic["path_word"],
                    title: comic["name"],
                    subTitle: author,
                    cover: comic["cover"],
                    tags: tags,
                    description: comic["datetime_updated"]
                }
            }

            return {
                comics: data["results"]["list"].map(parseComic),
                maxPage: Math.max(1, Math.ceil((Number(data.results.total) || 0) / limit))
            }
        },
        optionList: [
            {
                type: "select",
                options: [
                    "-全部",
                    "name-名称",
                    "author-作者",
                    "local-汉化组"
                ],
                label: "搜索选项"
            }
        ]
    }

    favorites = {
        multiFolder: false,
        addOrDelFavorite: async (comicId, folderId, isAdding) => {
            let is_collect = isAdding ? 1 : 0
            let token = this.loadData("token");
            let reqId = await this.getReqID();
            let comicData = await Network.get(
                `${this.apiUrl}/api/v3/comic2/${comicId}?in_mainland=true&request_id=${reqId}&platform=3`,
                this.headers
            )
            if (comicData.status !== 200) {
                throw `Invalid status code: ${comicData.status}`
            }
            let comic_id = JSON.parse(comicData.body).results.comic.uuid
            let res = await Network.post(
                `${this.apiUrl}/api/v3/member/collect/comic`,
                {
                    ...this.headers,
                    "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
                },
                `comic_id=${comic_id}&is_collect=${is_collect}&authorization=Token+${token}`
            )
            if (res.status === 401) {
                throw `Login expired`;
            }
            if (res.status !== 200) {
                throw `Invalid status code: ${res.status}`
            }
            return "ok"
        },
        loadComics: async (page, folder) => {
            let ordering = this.loadSetting('favorites_ordering') || '-datetime_updated';
            var res = await Network.get(
                `${this.apiUrl}/api/v3/member/collect/comics?limit=30&offset=${(page - 1) * 30}&free_type=1&ordering=${ordering}`,
                this.headers
            )

            if (res.status === 401) {
                throw `Login expired`
            }

            if (res.status !== 200) {
                throw `Invalid status code: ${res.status}`
            }

            let data = JSON.parse(res.body)

            function parseComic(comic) {
                if (comic["comic"] !== null && comic["comic"] !== undefined) {
                    comic = comic["comic"]
                }
                let tags = []
                if (comic["theme"] !== null && comic["theme"] !== undefined) {
                    tags = comic["theme"].map(t => t["name"])
                }
                let author = null

                if (Array.isArray(comic["author"]) && comic["author"].length > 0) {
                    author = comic["author"][0]["name"]
                }

                return {
                    id: comic["path_word"],
                    title: comic["name"],
                    subTitle: author,
                    cover: comic["cover"],
                    tags: tags,
                    description: comic["datetime_updated"]
                }
            }

            return {
                comics: data["results"]["list"].map(parseComic),
                maxPage: (data["results"]["total"] - (data["results"]["total"] % 21)) / 21 + 1
            }
        }
    }

    comic = {
        loadInfo: async (id) => {
            // 详情成功的镜像, 供 getChapters 优先使用
            let detailBase = null;
            // 镜像故障转移: 单个镜像的详情/章节接口可能被 210 风控或掐断, 依次换下一个镜像。
            // 镜像可能把 210 放在 HTTP 状态码, 也可能放在 200 响应的 body.code 里。
            const endpoints = this.orderedEndpoints();
            let remember = (base) => this.saveData("_lastGoodEndpoint", base);
            let is210 = (res) => {
                if (res.status === 210) return true;
                if (res.status !== 200) return false;
                try { return JSON.parse(res.body).code === 210; } catch (e) { return false; }
            };
            let errMsgOf = (res) => {
                try {
                    let body = JSON.parse(res.body);
                    return body.message || body.results?.detail || "";
                } catch (e) {
                    return "";
                }
            };

            let getChapters = async (id, groups) => {
                let fetchSingle = async (id, path) => {
                    let reqId = await this.getReqID();
                    let chapterUrl = (base, offset) => this.copyRegion === "0" || !reqId
                        ? `${base}/api/v3/comic/${id}/group/${path}/chapters?limit=100&offset=${offset}&in_mainland=false`
                        : `${base}/api/v3/comic/${id}/group/${path}/chapters?limit=100&offset=${offset}&in_mainland=true&request_id=${reqId}`;
                    let lastErr = "章节列表加载失败";
                    // 详情成功的镜像优先用于章节, 避免每次请求都从头试错
                    let order = detailBase
                        ? [detailBase].concat(endpoints.filter((e) => e !== detailBase))
                        : endpoints;
                    for (let base of order) {
                        try {
                            let res = await Network.get(chapterUrl(base, 0), this.headers);
                            if (res.status !== 200) {
                                lastErr = is210(res) ? (errMsgOf(res) || `210 风控`) : `Invalid status code: ${res.status}`;
                                continue;
                            }
                            let data = JSON.parse(res.body);
                            if (data.code === 210) {
                                lastErr = data.message || "210 风控";
                                continue;
                            }
                            if (!data.results || !Array.isArray(data.results.list)) {
                                lastErr = data.message || "章节列表结构异常";
                                continue;
                            }
                            let eps = new Map();
                            data.results.list.forEach((e) => {
                                eps.set(e.uuid, e.name);
                            });
                            let maxChapter = data.results.total;
                            if (maxChapter > 100) {
                                let offset = 100;
                                while (offset < maxChapter) {
                                    res = await Network.get(chapterUrl(base, offset), this.headers);
                                    if (res.status !== 200) {
                                        throw `Invalid status code: ${res.status}`;
                                    }
                                    data = JSON.parse(res.body);
                                    data.results.list.forEach((e) => {
                                        eps.set(e.uuid, e.name);
                                    });
                                    offset += 100;
                                }
                            }
                            remember(base);
                            return eps;
                        } catch (e) {
                            lastErr = e.toString();
                        }
                    }
                    throw lastErr;
                };
                let keys = Object.keys(groups);
                let result = {};
                for (let group of keys) {
                    let path = groups[group]["path_word"];
                    result[group] = await fetchSingle(id, path);
                    if (keys.length > 1) {
                        await new Promise(r => setTimeout(r, 120));
                    }
                }
                if (this.isAppVersionAfter("1.3.0")) {
                    // 支持多分组
                    let sortedResult = new Map();
                    for (let key of keys) {
                        let name = groups[key]["name"];
                        sortedResult.set(name, result[key]);
                    }
                    return sortedResult;
                } else {
                    // 合并所有分组
                    let merged = new Map();
                    for (let key of keys) {
                        for (let [k, v] of result[key]) {
                            merged.set(k, v);
                        }
                    }
                    return merged;
                }
            }

            let reqId = await this.getReqID();
            let detailQuery = this.copyRegion === "0" || !reqId
                ? `in_mainland=false&platform=3`
                : `in_mainland=true&request_id=${reqId}&platform=3`;

            // Keep the detail request and favorite lookup serial to avoid a burst.
            let comicRes = null;
            let lastDetailErr = "未能加载作品详情";
            for (let base of endpoints) {
                let res;
                const headers = this.headers;
                try {
                    res = await Network.get(`${base}/api/v3/comic2/${id}?${detailQuery}`, headers);
                } catch (error) {
                    if (this.loadData("token") || this.isLogged) throw error;
                    lastDetailErr = error;
                    continue;
                }
                if (res.status !== 200) {
                    if (is210(res)) {
                        lastDetailErr = errMsgOf(res) || "作品不可用或受限";
                    } else {
                        lastDetailErr = `Invalid status code: ${res.status}`;
                    }
                    continue;
                }
                let parsed;
                try {
                    parsed = JSON.parse(res.body);
                } catch (e) {
                    lastDetailErr = "详情响应不是合法 JSON";
                    continue;
                }
                if (parsed.code === 210) {
                    lastDetailErr = parsed.message || parsed.results?.detail || "作品不可用或受限";
                    continue;
                }
                if (!parsed.results || !parsed.results.comic) {
                    lastDetailErr = parsed.results?.detail || parsed.message || "未能加载作品详情";
                    continue;
                }
                comicRes = parsed;
                detailBase = base;
                break;
            }
            if (!comicRes) {
                throw lastDetailErr;
            }
            remember(detailBase);

            // 收藏状态只是附加信息, 查不到不应让整个详情页失败
            let isFavorite = false;
            try {
                let favRes = await Network.get(`${detailBase}/api/v3/comic2/${id}/query`, this.headers);
                if (favRes.status === 200) {
                    let favJson = JSON.parse(favRes.body);
                    if (favJson.code === 200) {
                        isFavorite = favJson.results?.collect != null;
                    }
                }
            } catch (e) { }

            let data = comicRes.results;
            let comicData = data.comic;

            let title = comicData.name;
            let cover = comicData.cover;
            let authors = comicData.author.map(e => e.name);
            // author_path_word_dict长度限制为最大100
            if (Object.keys(this.author_path_word_dict).length > 100) {
                this.author_path_word_dict = {};
            }
            // 储存author对应的path_word
            comicData.author.forEach(e => (this.author_path_word_dict[e.name] = e.path_word));
            let tags = comicData.theme.map(e => e?.name).filter(name => name !== undefined && name !== null);
            let updateTime = comicData.datetime_updated ? comicData.datetime_updated : "";
            let description = comicData.brief;
            let chapters = await getChapters(id, data.groups);
            let status = comicData.status.display;

            return {
                title: title,
                cover: cover,
                description: description,
                tags: {
                    "作者": authors,
                    "更新": [updateTime],
                    "标签": tags,
                    "状态": [status],
                },
                chapters: chapters,
                isFavorite: isFavorite,
                subId: comicData.uuid
            }
        },
        loadEp: async (comicId, epId) => {
            let attempt = 0;
            const maxAttempts = 3;
            let lastErr = "章节加载失败";
            let failFast = (message) => {
                throw { copyMangaFailFast: true, message: message };
            };

            const endpoints = this.orderedEndpoints();
            // 镜像级 210 的最后一条错误信息: 全部镜像都失败时据此报错
            let mirrorBlocked = null;

            for (let base of endpoints) {
                attempt = 0;
                while (attempt < maxAttempts) {
                    try {
                        let reqId = await this.getReqID();
                        let epUrl = this.copyRegion === "0" || !reqId
                            ? `${base}/api/v3/comic/${comicId}/chapter2/${epId}?in_mainland=false`
                            : `${base}/api/v3/comic/${comicId}/chapter2/${epId}?in_mainland=true&request_id=${reqId}`;
                        
                        let res = await Network.get(epUrl, this.headers);

                        // 210 既可能出现在 HTTP 状态码, 也可能出现在 200 响应的 body.code
                        let body = null;
                        try { body = JSON.parse(res.body); } catch (e) { body = null; }
                        if (res.status === 210 || (res.status === 200 && body && body.code === 210)) {
                            let errMsg = "";
                            let waitSeconds = 0;
                            try {
                                errMsg = (body && (body.message || body.results?.detail)) || "";
                                let match = errMsg.match(/Expected available in\s+(\d+)\s*seconds/i);
                                if (match && match[1]) {
                                    waitSeconds = parseInt(match[1]);
                                }
                            } catch (e) {}

                            if (waitSeconds > 0) {
                                // 账号级限频: 换镜像无效, 只在本镜像上等待重试
                                if (waitSeconds > 25) {
                                    failFast(`拷贝漫画限频，请等待 ${waitSeconds} 秒后重试`);
                                }
                                await new Promise(r => setTimeout(r, waitSeconds * 1000 + 200));
                                attempt++;
                                continue;
                            }

                            // 设备/版本级风控: 各镜像判定并不一致(实测同一请求在 A 镜像 210、B 镜像 200),
                            // 所以先换下一个镜像, 全部镜像都拒绝才报错。
                            mirrorBlocked = errMsg || "拷贝漫画返回 210 风控限制，请稍后重试或使用官方客户端";
                            lastErr = mirrorBlocked;
                            break;
                        }

                        if (res.status !== 200) {
                            lastErr = `HTTP ${res.status}`;
                            break;
                        }

                        let data = body;
                        if (!data || !data.results || !data.results.chapter || !data.results.chapter.contents) {
                            lastErr = (data && data.message) ? data.message : "章节数据为空";
                            break;
                        }
                        this.saveData("_lastGoodEndpoint", base);

                        let imagesUrls = data.results.chapter.contents.map((e) => e.url);
                        let orders = data.results.chapter.words || [];
                        let hdImagesUrls = imagesUrls.map((url) =>
                            url.replace(/([./])c\d+x\.[a-zA-Z]+$/, `$1c${this.imageQuality}x.webp`)
                        );

                        let images = new Array(hdImagesUrls.length).fill("");
                        if (orders.length === hdImagesUrls.length) {
                            for (let i = 0; i < hdImagesUrls.length; i++) {
                                images[orders[i]] = hdImagesUrls[i];
                            }
                        } else {
                            images = hdImagesUrls;
                        }

                        return {
                            images: images,
                        };
                    } catch (e) {
                        if (e && e.copyMangaFailFast) {
                            throw e.message;
                        }
                        lastErr = e.toString();
                        attempt++;
                    }
                }
            }
            throw (mirrorBlocked || lastErr);
        },
        onImageLoad: (url, comicId, epId) => {
            let now = new Date(Date.now());
            let year = now.getFullYear();
            let month = (now.getMonth() + 1).toString().padStart(2, '0');
            let day = now.getDate().toString().padStart(2, '0');
            return {
                headers: {
                    "User-Agent": "COPY/3.0.9",
                    "source": "copyApp",
                    "referer": "com.copymanga.app-3.0.9",
                    "version": "3.0.9",
                    "platform": "3",
                    "dt": `${year}.${month}.${day}`,
                }
            };
        },
        loadComments: async (comicId, subId, page, replyTo) => {
            let url = `${this.apiUrl}/api/v3/comments?comic_id=${subId}&limit=20&offset=${(page - 1) * 20}`;
            if (replyTo) {
                url = url + `&reply_id=${replyTo}&_update=true`;
            }
            let res = await Network.get(
                url,
                this.headers,
            );

            if (res.status !== 200) {
                if (res.status === 210) {
                    throw "210：注冊用戶一天可以發5條評論"
                }
                throw `Invalid status code: ${res.status}`;
            }

            let data = JSON.parse(res.body);

            let total = data.results.total;

            return {
                comments: data.results.list.map(e => {
                    return {
                        userName: replyTo ? `${e.user_name}  👉  ${e.parent_user_name}` : e.user_name, // 拷贝的回复页并没有楼中楼（所有回复都在一个response中），但会显示谁回复了谁。所以加上👉显示。
                        avatar: e.user_avatar,
                        content: e.comment,
                        time: e.create_at,
                        replyCount: e.count,
                        id: e.id,
                    }
                }),
                maxPage: (total - (total % 20)) / 20 + 1,
            }
        },
        sendComment: async (comicId, subId, content, replyTo) => {
            let token = this.loadData("token");
            if (!token) {
                throw "未登录"
            }
            if (!replyTo) {
                replyTo = '';
            }
            let res = await Network.post(
                `${this.apiUrl}/api/v3/member/comment`,
                {
                    ...this.headers,
                    "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
                },
                `comic_id=${subId}&comment=${encodeURIComponent(content)}&reply_id=${replyTo}`,
            );

            if (res.status === 401) {
                throw "Login expired";
            }

            if (res.status !== 200) {
                throw `Invalid status code: ${res.status}`;
            } else {
                return "ok"
            }
        },
        loadChapterComments: async (comicId, epId, page, replyTo) => {
            let url = `${this.apiUrl}/api/v3/roasts?chapter_id=${epId}&limit=20&offset=${(page - 1) * 20}`;
            let res = await Network.get(
                url,
                this.headers,
            );

            if (res.status !== 200) {
                throw `Invalid status code: ${res.status}`;
            }

            let data = JSON.parse(res.body);

            let total = data.results.total;

            return {
                comments: data.results.list.map(e => {
                    return {
                        userName: e.user_name,
                        avatar: e.user_avatar,
                        content: e.comment,
                        time: e.create_at,
                        replyCount: null,
                        id: null,
                    }
                }),
                maxPage: (total - (total % 20)) / 20 + 1,
            }
        },
        sendChapterComment: async (comicId, epId, content, replyTo) => {
            let token = this.loadData("token");
            if (!token) {
                throw "未登录"
            }
            let res = await Network.post(
                `${this.apiUrl}/api/v3/member/roast`,
                {
                    ...this.headers,
                    "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
                },
                `chapter_id=${epId}&roast=${encodeURIComponent(content)}`,
            );

            if (res.status === 401) {
                throw `Login expired`;
            }

            if (res.status !== 200) {
                if (res.status === 210) {
                    throw `210:评论过于频繁或评论内容过短过长`;
                }
                throw `Invalid status code: ${res.status}`;
            } else {
                return "ok"
            }
        },
        onClickTag: (namespace, tag) => {
            if (namespace === "标签") {
                return {
                    // 'search' or 'category'
                    action: 'category',
                    keyword: `${tag}`,
                    // {string?} only for category action
                    param: null,
                }
            }
            if (namespace === "作者") {
                return {
                    // 'search' or 'category'
                    action: 'search',
                    keyword: `${namespace}:${tag}`,
                    // {string?} only for category action
                    param: null,
                }
            }
            throw "未支持此类Tag检索"
        }
    }

    settings = {
        favorites_ordering: {
            title: "收藏排序方式",
            type: "select",
            options: [
                {
                    value: '-datetime_updated',
                    text: '更新时间'
                },
                {
                    value: '-datetime_modifier',
                    text: '收藏时间'
                },
                {
                    value: '-datetime_browse',
                    text: '阅读时间'
                }
            ],
            default: '-datetime_updated',
        },
        region: {
            title: "CDN线路",
            type: "select",
            options: [
                {
                    value: "1",
                    text: '大陆线路'
                },
                {
                    value: "0",
                    text: '海外线路'
                },
            ],
            default: CopyManga.defaultCopyRegion,
        },
        image_quality: {
            title: "图片质量",
            type: "select",
            options: [
                {
                    value: '800',
                    text: '低 (800)'
                },
                {
                    value: '1200',
                    text: '中 (1200)'
                },
                {
                    value: '1500',
                    text: '高 (1500)'
                }
            ],
            default: CopyManga.defaultImageQuality,
        },
        search_api: {
            title: "搜索方式",
            type: "select",
            options: [
                {
                    value: 'baseAPI',
                    text: '基础API'
                },
                {
                    value: 'webAPI',
                    text: '网页端API'
                }
            ],
            default: 'baseAPI'
        },
        base_url: {
            title: "API地址",
            type: "input",
            validator: '^(?!:\\/\\/)(?=.{1,253})([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\\.)+[a-zA-Z]{2,}$',
            default: CopyManga.defaultApiUrl,
        },
        clear_device_info: {
            title: "清除设备信息",
            type: "callback",
            buttonText: "点击清除设备信息",
            callback: () => {
                this.deleteData("_deviceinfo");
                this.deleteData("_device");
                this.deleteData("_pseudoid");
                this.refreshAppApi();
            }
        },
        // version: {
        //     title: "拷贝版本（重启APP生效）",
        //     type: "input",
        //     default: CopyManga.defaultCopyVersion,
        // },
        // platform: {
        //     title: "平台代号（重启APP生效）",
        //     type: "input",
        //     validator: '^\\d+(?:\\.\\d+)*$',
        //     default: CopyManga.defaultCopyPlatform,
        // },
    }

    /**
     * Check if the current app version is after the target version
     * @param target {string} target version
     * @returns {boolean} true if the current app version is after the target version
     */
    isAppVersionAfter(target) {
        let current = APP.version
        let targetArr = target.split('.')
        let currentArr = current.split('.')
        for (let i = 0; i < 3; i++) {
            if (parseInt(currentArr[i]) < parseInt(targetArr[i])) {
                return false
            }
        }
        return true
    }

    async refreshSearchApi() {
        let url = "https://www.copy20.com/search"
        let res = await fetch(url)
        let searchApi = ""
        if (res.status === 200) {
            let text = await res.text()
            let match = text.match(/const countApi = "([^"]+)"/)
            if (match && match[1]) {
                CopyManga.searchApi = match[1]
            }
        }
    }

    async refreshAppApi() {
        // Disabled to prevent memory corruption
    }
}
