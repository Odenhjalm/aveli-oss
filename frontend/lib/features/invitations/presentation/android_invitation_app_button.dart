import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

class AndroidInvitationAppButton extends StatelessWidget {
  const AndroidInvitationAppButton({super.key, required this.location});

  final String? location;

  @override
  Widget build(BuildContext context) {
    final route = Uri.tryParse(location ?? '');
    if (!kIsWeb ||
        defaultTargetPlatform != TargetPlatform.android ||
        route == null ||
        !isLiveInvitationUri(route)) {
      return const SizedBox.shrink();
    }
    final target = Uri(
      path: route.path,
      queryParameters: {'live_lesson': route.queryParameters['live_lesson']!},
    );
    final fallback = Uri.encodeComponent('https://app.example.invalid/#$target');
    final intent = Uri.parse(
      'intent://open$target#Intent;scheme=avelilesson;'
      'S.browser_fallback_url=$fallback;end',
    );
    return TextButton(
      onPressed: () => launchUrl(intent, webOnlyWindowName: '_self'),
      child: const Text('Öppna i Aveli-appen'),
    );
  }
}
