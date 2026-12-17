import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'media_arbitration_controller.dart';

class MediaArbitrationClaimHandle {
  MediaArbitrationClaimHandle({
    required String id,
    required MediaPlaybackDomain domain,
    String? owner,
  }) : _id = id,
       _domain = domain,
       _owner = owner;

  ProviderContainer? _container;
  String _id;
  MediaPlaybackDomain _domain;
  String? _owner;
  bool _active = false;
  int _revision = 0;

  void bind(BuildContext context) {
    _container ??= _maybeContainerOf(context);
  }

  void update({
    required String id,
    required MediaPlaybackDomain domain,
    String? owner,
  }) {
    if (_id == id && _domain == domain && _owner == owner) {
      return;
    }
    final wasActive = _active;
    release();
    _id = id;
    _domain = domain;
    _owner = owner;
    if (wasActive) {
      acquire();
    }
  }

  void setActive(bool active) {
    if (active) {
      acquire();
      return;
    }
    release();
  }

  void acquire() {
    final id = _id.trim();
    if (_active || id.isEmpty) {
      return;
    }
    final container = _container;
    if (container == null) {
      return;
    }
    _active = true;
    final revision = ++_revision;
    final domain = _domain;
    final owner = _owner;
    Future<void>.microtask(() {
      if (!_active || revision != _revision || id != _id.trim()) {
        return;
      }
      try {
        container
            .read(mediaArbitrationControllerProvider.notifier)
            .acquireClaim(id: id, domain: domain, owner: owner);
      } on Object {
      }
    });
  }

  void release() {
    if (!_active) {
      return;
    }
    final id = _id.trim();
    _active = false;
    _revision++;
    final container = _container;
    if (container == null || id.isEmpty) {
      return;
    }
    Future<void>.microtask(() {
      try {
        container
            .read(mediaArbitrationControllerProvider.notifier)
            .releaseClaim(id);
      } on Object {
      }
    });
  }

  void dispose() {
    release();
  }
}

String mediaPlaybackClaimId({
  required MediaPlaybackDomain domain,
  required String source,
  String? mediaId,
}) {
  final key = (mediaId == null || mediaId.trim().isEmpty)
      ? source.trim()
      : mediaId.trim();
  if (key.isEmpty) {
    return '';
  }
  return '${domain.name}:$key';
}

ProviderContainer? _maybeContainerOf(BuildContext context) {
  try {
    return ProviderScope.containerOf(context, listen: false);
  } on Object {
    return null;
  }
}
