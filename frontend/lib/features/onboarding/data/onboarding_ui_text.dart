class OnboardingUiText {
  const OnboardingUiText(this.values);
  final Map<String, String> values;

  factory OnboardingUiText.fromJson(Map<String, dynamic> json) {
    const keys = [
      'version',
      'notice_loading',
      'notice_failed',
      'retry',
      'save_failed',
      'session_expired',
      'membership_failed',
    ];
    final values = <String, String>{};
    for (final key in keys) {
      final value = json[key];
      if (value is! String || value.trim().isEmpty) {
        throw FormatException('Missing onboarding UI text: $key');
      }
      values[key] = value;
    }
    return OnboardingUiText(Map.unmodifiable(values));
  }

  String get noticeLoading => values['notice_loading']!;
  String get noticeFailed => values['notice_failed']!;
  String get retry => values['retry']!;
  String get saveFailed => values['save_failed']!;
  String get sessionExpired => values['session_expired']!;
  String get membershipFailed => values['membership_failed']!;
}
