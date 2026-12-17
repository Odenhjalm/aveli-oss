import 'package:flutter/material.dart';

import 'boot_palette.dart';
import 'cold_start_presentation.dart';

class AuthBootPage extends StatefulWidget {
  const AuthBootPage({super.key});

  @override
  State<AuthBootPage> createState() => _AuthBootPageState();
}

class _AuthBootPageState extends State<AuthBootPage> {
  ColdStartPresentation? _presentation;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final next = ColdStartPresentationScope.maybeOf(context);
    if (_presentation != next) {
      _presentation?.release(this);
      _presentation = next;
      next?.hold(this);
    }
  }

  @override
  void dispose() {
    _presentation?.release(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final brightness = Theme.of(context).brightness;
    return Scaffold(
      backgroundColor: BootPalette.background(brightness),
      body: Semantics(
        label: 'Aveli förbereds',
        child: Center(child: BootLogo(brightness: brightness)),
      ),
    );
  }
}
