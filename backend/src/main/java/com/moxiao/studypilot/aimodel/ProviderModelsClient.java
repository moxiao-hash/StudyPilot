package com.moxiao.studypilot.aimodel;

import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLSocketFactory;
import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.Socket;
import java.net.SocketAddress;
import java.net.URI;
import java.net.UnknownHostException;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.function.Supplier;

@Component
public class ProviderModelsClient {
    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 15000;
    private static final int MAX_RESPONSE_BYTES = 2 * 1024 * 1024;
    private static final String PUBLIC_ONLY = "模型列表仅能从公网 HTTPS 地址获取";
    private final ObjectMapper mapper;
    private final SSLSocketFactory sockets = new PublicTlsSockets();

    public ProviderModelsClient(ObjectMapper mapper) {
        this.mapper = mapper;
    }

    public Discovery fetch(String baseUrl, String key) {
        if (baseUrl.endsWith("/v1")) {
            return fetchFrom(baseUrl, key);
        }
        try {
            return fetchFrom(baseUrl + "/v1", key);
        } catch (UpstreamFailure versioned) {
            try {
                return fetchFrom(baseUrl, key);
            } catch (UpstreamFailure unversioned) {
                throw versioned.isAuthenticationFailure() ? versioned : unversioned;
            }
        }
    }

    private Discovery fetchFrom(String baseUrl, String key) {
        HttpsURLConnection connection = null;
        try {
            URI uri = URI.create(baseUrl + "/models");
            connection = openConnection(uri);
            connection.setSSLSocketFactory(sockets);
            connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
            connection.setReadTimeout(READ_TIMEOUT_MS);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("User-Agent", "StudyPilot/1.0");
            connection.setRequestProperty("Accept", "application/json");
            if (key != null) {
                connection.setRequestProperty("Authorization", "Bearer " + key);
            }
            int status = connection.getResponseCode();
            if (status != 200) {
                throw new UpstreamFailure(status);
            }
            try (var body = connection.getInputStream()) {
                byte[] json = body.readNBytes(MAX_RESPONSE_BYTES + 1);
                if (json.length > MAX_RESPONSE_BYTES) {
                    throw new UpstreamFailure(0);
                }
                JsonNode data = mapper.readTree(json).path("data");
                if (!data.isArray()) {
                    throw new UpstreamFailure(0);
                }
                Set<String> ids = new TreeSet<>();
                for (JsonNode entry : data) {
                    JsonNode id = entry.path("id");
                    if (id.isTextual() && !id.asText().isBlank() && id.asText().length() <= 160) {
                        ids.add(id.asText());
                    }
                }
                return new Discovery(baseUrl, List.copyOf(ids));
            }
        } catch (IOException | tools.jackson.core.JacksonException exception) {
            throw new UpstreamFailure(0);
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    HttpsURLConnection openConnection(URI uri) throws IOException {
        for (InetAddress address : InetAddress.getAllByName(uri.getHost())) {
            if (!PublicTlsSockets.isPublic(address)) {
                throw new IllegalArgumentException(PUBLIC_ONLY);
            }
        }
        return (HttpsURLConnection) uri.toURL().openConnection(Proxy.NO_PROXY);
    }

    public record Discovery(String resolvedBaseUrl, List<String> models) {}

    private static final class UpstreamFailure extends IllegalArgumentException {
        private final int status;

        private UpstreamFailure(int status) {
            super(switch (status) {
                case 401, 403 -> "API Key 鉴权失败（HTTP " + status + "），请核对 Key 是否正确";
                case 404 -> "未找到模型列表接口（HTTP 404），请确认请求链接是否正确（例如末尾是否需要 /v1）";
                default -> "无法获取远端模型列表，请检查请求链接和网络";
            });
            this.status = status;
        }

        private boolean isAuthenticationFailure() {
            return status == 401 || status == 403;
        }
    }

    static final class PublicTlsSockets extends SSLSocketFactory {
        private final SSLSocketFactory delegate;
        private final Supplier<Socket> plainSockets;

        private PublicTlsSockets() {
            this((SSLSocketFactory) SSLSocketFactory.getDefault(), PublicSocket::new);
        }

        PublicTlsSockets(SSLSocketFactory delegate, Supplier<Socket> plainSockets) {
            this.delegate = delegate;
            this.plainSockets = plainSockets;
        }

        @Override
        public Socket createSocket() {
            return plainSockets.get();
        }

        @Override
        public Socket createSocket(Socket socket, String host, int port, boolean close) throws IOException {
            requirePublic(socket.getInetAddress());
            return delegate.createSocket(socket, host, port, close);
        }

        @Override
        public Socket createSocket(String host, int port) throws IOException {
            return createSocket(host, InetAddress.getByName(host), port, null);
        }

        @Override
        public Socket createSocket(String host, int port, InetAddress local, int localPort) throws IOException {
            return createSocket(host, InetAddress.getByName(host), port, new InetSocketAddress(local, localPort));
        }

        @Override
        public Socket createSocket(InetAddress host, int port) throws IOException {
            return createSocket(new InetSocketAddress(host, port).getHostString(), host, port, null);
        }

        @Override
        public Socket createSocket(InetAddress host, int port, InetAddress local, int localPort) throws IOException {
            return createSocket(new InetSocketAddress(host, port).getHostString(), host, port,
                    new InetSocketAddress(local, localPort));
        }

        private Socket createSocket(String host, InetAddress address, int port, InetSocketAddress local) throws IOException {
            requirePublic(address);
            Socket socket = createSocket();
            try {
                if (local != null) {
                    socket.bind(local);
                }
                socket.connect(new InetSocketAddress(address, port), CONNECT_TIMEOUT_MS);
                return delegate.createSocket(socket, host, port, true);
            } catch (IOException | RuntimeException failure) {
                try {
                    socket.close();
                } catch (IOException closeFailure) {
                    failure.addSuppressed(closeFailure);
                }
                throw failure;
            }
        }

        @Override
        public String[] getDefaultCipherSuites() { return delegate.getDefaultCipherSuites(); }
        @Override
        public String[] getSupportedCipherSuites() { return delegate.getSupportedCipherSuites(); }

        // HttpsURLConnection can also connect an unbound socket before layering TLS over it.
        private static final class PublicSocket extends Socket {
            private PublicSocket() {
                super(Proxy.NO_PROXY);
            }

            @Override
            public void connect(SocketAddress endpoint, int timeout) throws IOException {
                InetSocketAddress address = (InetSocketAddress) endpoint;
                if (address.isUnresolved()) {
                    throw new UnknownHostException(address.getHostString());
                }
                requirePublic(address.getAddress());
                super.connect(address, timeout);
            }
        }

        private static void requirePublic(InetAddress address) throws IOException {
            if (!isPublic(address)) {
                throw new IOException(PUBLIC_ONLY);
            }
        }

        private static boolean isPublic(InetAddress address) {
            byte[] ip = address.getAddress();
            int first = Byte.toUnsignedInt(ip[0]);
            int second = Byte.toUnsignedInt(ip[1]);
            int third = Byte.toUnsignedInt(ip[2]);
            if (address instanceof Inet4Address) {
                return first > 0 && first < 224 && first != 10 && first != 127
                        && !(first == 100 && second >= 64 && second <= 127)
                        && !(first == 169 && second == 254)
                        && !(first == 172 && second >= 16 && second <= 31)
                        && !(first == 192 && (second == 168 || (second == 0 && (third == 0 || third == 2))
                                || (second == 88 && third == 99)))
                        && !(first == 198 && (second == 18 || second == 19 || (second == 51 && third == 100)))
                        && !(first == 203 && second == 0 && third == 113);
            }
            return (first & 0xe0) == 0x20 && !(first == 0x20 && second == 2)
                    && !(first == 0x20 && second == 1 && (third < 2 || (third == 0x0d && ip[3] == (byte) 0xb8)))
                    && !(first == 0x3f && second == 0xff);
        }
    }
}
