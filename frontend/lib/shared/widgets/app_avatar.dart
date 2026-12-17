import 'package:flutter/material.dart';
import 'package:aveli/shared/widgets/app_network_image.dart';

class AppAvatar extends StatelessWidget {
  const AppAvatar({
    super.key,
    this.url,
    this.size = 52,
    this.icon = Icons.person_outline,
  });

  final String? url;
  final double size;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final hasUrl = url != null && url!.isNotEmpty;
    return ClipOval(
      child: SizedBox(
        width: size,
        height: size,
        child: hasUrl
            ? AppNetworkImage(
                url: url!,
                fit: BoxFit.cover,
                requiresAuth: true,
                error: _fallbackIcon(context),
              )
            : _fallbackIcon(context),
      ),
    );
  }

  Widget _fallbackIcon(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      color: theme.colorScheme.surfaceContainerHigh,
      alignment: Alignment.center,
      child: Icon(icon, color: theme.colorScheme.onSurface),
    );
  }
}
