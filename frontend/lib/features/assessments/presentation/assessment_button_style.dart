import 'package:flutter/material.dart';

ButtonStyle assessmentFilledButtonStyle() => ButtonStyle(
  foregroundColor: WidgetStateProperty.resolveWith((states) {
    return states.contains(WidgetState.disabled) ? null : Colors.black;
  }),
  side: WidgetStateProperty.resolveWith((states) {
    return states.contains(WidgetState.focused) &&
            !states.contains(WidgetState.disabled)
        ? const BorderSide(color: Colors.black, width: 3)
        : BorderSide.none;
  }),
);
