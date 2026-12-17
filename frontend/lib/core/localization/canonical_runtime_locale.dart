import 'package:flutter/widgets.dart';

const Locale kCanonicalRuntimeLocale = Locale('sv', 'SE');

const List<Locale> kCanonicalRuntimeSupportedLocales = <Locale>[
  kCanonicalRuntimeLocale,
];

Locale resolveCanonicalRuntimeLocale(
  List<Locale>? deviceLocales,
  Iterable<Locale> supportedLocales,
) {
  return kCanonicalRuntimeLocale;
}
