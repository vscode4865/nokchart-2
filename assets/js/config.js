/**
 * 녹차트2 공통 설정 파일
 * ------------------------------------------------------------------
 * 프로그래밍을 잘 모르셔도 이 파일의 true / false 값이나 단어 목록만
 * 바꾸면 사이트 전체에 바로 반영되도록 한곳에 모아 두었습니다.
 */
window.NOKCHART_CONFIG = {
  siteTitle: "녹차트 2 (프로토타입)",
  channel: {
    name: "녹두로",
    id: "6e06f5e1907f17eff543abd06cb62891",
    chzzkUrl: "https://chzzk.naver.com/6e06f5e1907f17eff543abd06cb62891",
  },

  /**
   * 기능 켜기 / 끄기 스위치
   */
  features: {
    /**
     * [채팅 친 인원수 표시 스위치]
     * - 닉네임이나 아이디는 전혀 저장하지 않고 '숫자(인원수)'만 셉니다.
     * - 추후 완전히 빼고 싶으시면 아래 값을 false로 바꾸세요.
     *   (화면 표시, 하이라이트 카드, CSV 내보내기 항목에서 모두 사라집니다.)
     */
    enableParticipantCount: true,

    /**
     * 예전 녹차트(nokchart/ddai)의 기록 날짜를 달력에 외부 링크로 함께 표시합니다.
     * 예전 자료는 이 저장소에 복사하지 않습니다.
     */
    enableLegacyLinks: true,
  },

  /**
   * 원본 녹차트(외부 사이트) 연결 주소
   */
  legacy: {
    siteName: "예전 녹차트 (원본)",
    baseUrl: "https://nokchart.github.io/ddai/",
    listUrl: "https://nokchart.github.io/ddai/list.json",
    dashboardUrl: "https://nokchart.github.io/ddai/dashboard.html?file=",
    emoticonBaseUrl: "https://nokchart.github.io/ddai/emoticon/",
    note: "2024-04-07 ~ 2026-11-06 기록은 원본 제작자의 사이트로 바로 연결됩니다.",
  },

  /**
   * 데이터 경로 (새 기록)
   */
  paths: {
    catalogUrl: "data/catalog.json",
    emotesUrl: "data/emotes.json",
  },

  /**
   * 반응 단어 목록
   * - 'ㅈㅅ'과 신설 항목 '꺼억/아죄송'을 분리하고, 'ㅈㅅ'에서 'ㅇㅈㅅ'·'아ㅈㅅ' 중복 집계를 제외(exclude)했습니다.
   * - 신설 항목('꺼억/아죄송', 'ㅇㅆㅂㅅㅇ')은 데이터는 수집하되 그래프 기본 표시는 꺼둠(defaultVisible: false)입니다.
   * - 나중에 단어를 늘리거나 이름을 바꿀 때 이 배열만 수정하면 됩니다.
   */
  reactions: [
    {
      key: "laugh",
      label: "ㅋㅋ",
      shortLabel: "ㅋㅋ",
      color: "#89b4fa",
      bg: "rgba(137, 180, 250, 0.18)",
      defaultVisible: true,
      patterns: ["ㅋㅋ", "ㅎㅎ"],
    },
    {
      key: "question",
      label: "?",
      shortLabel: "?",
      color: "#f38ba8",
      bg: "rgba(243, 139, 168, 0.18)",
      defaultVisible: true,
      patterns: ["?", "엥", "엥?", "네? 엥?"],
    },
    {
      key: "sorry",
      label: "ㅈㅅ",
      shortLabel: "ㅈㅅ",
      color: "#a6e3a1",
      bg: "rgba(166, 227, 161, 0.18)",
      defaultVisible: true,
      patterns: ["ㅈㅅ"],
      exclude: ["ㅇㅈㅅ", "아ㅈㅅ", "안ㅈㅅ"],
      aliases: ["sorry_gguk"],
    },
    {
      key: "hype",
      label: "캬",
      shortLabel: "캬",
      color: "#94e2d5",
      bg: "rgba(148, 226, 213, 0.18)",
      defaultVisible: true,
      patterns: ["캬"],
    },
    {
      key: "shock",
      label: "ㄷㄷ/헉",
      shortLabel: "ㄷㄷ/헉",
      color: "#fab387",
      bg: "rgba(250, 179, 135, 0.18)",
      defaultVisible: true,
      patterns: ["ㄷㄷ", "헉", "뭣"],
    },
    {
      key: "gguk_sorry",
      label: "꺼억/아죄송",
      shortLabel: "꺼억/아죄송",
      color: "#f5c2e7",
      bg: "rgba(245, 194, 231, 0.18)",
      defaultVisible: false,
      patterns: ["ㅇㅈㅅ", "아ㅈㅅ", "안ㅈㅅ", "앚ㅅ", "아죄송", "안죄송", "꺼억", "77ㅓ억", "ㄲ억", "끄윽"],
    },
    {
      key: "stay",
      label: "ㅇㅆㅂㅅㅇ",
      shortLabel: "ㅇㅆㅂㅅㅇ",
      color: "#f9e2af",
      bg: "rgba(249, 226, 175, 0.18)",
      defaultVisible: false,
      patterns: ["ㅇㅆㅂㅅㅇ", "ㅇㅆㅄㅇ", "이써보세요", "있어보세요", "잇어보세요"],
    },
  ],
};
