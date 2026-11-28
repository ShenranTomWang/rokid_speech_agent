const locationTimeout = 3000;

export function currentLocation(signal) {
    const geolocation = typeof navigator === 'undefined' ? null : navigator.geolocation;
    if (!geolocation?.getCurrentPosition || signal?.aborted) {
        return Promise.resolve('');
    }

    return new Promise(resolve => {
        const cancel = () => finish('');
        const timer = setTimeout(cancel, locationTimeout);
        function finish(location) {
            clearTimeout(timer);
            signal?.removeEventListener('abort', cancel);
            resolve(location);
        }

        signal?.addEventListener('abort', cancel, { once: true });
        try {
            geolocation.getCurrentPosition(
                position => {
                    const { latitude, longitude } = position?.coords ?? {};
                    if (!Number.isFinite(latitude) || Math.abs(latitude) > 90
                        || !Number.isFinite(longitude) || Math.abs(longitude) > 180) {
                        finish('');
                        return;
                    }
                    finish('Current approximate user location (latitude, longitude): '
                        + latitude.toFixed(2) + ', ' + longitude.toFixed(2) + '.');
                },
                cancel,
                { maximumAge: 0, timeout: locationTimeout },
            );
        } catch {
            cancel();
        }
    });
}
