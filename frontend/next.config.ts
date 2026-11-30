import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  allowedDevOrigins: ["100.114.117.97", "localhost", "127.0.0.1"],
  webpack(config) {
    config.module.rules.unshift({
      test: /[\\/]app[\\/]globals\.css$/,
      enforce: "pre",
      use: [{ loader: require.resolve("@tailwindcss/turbopack") }],
    });
    return config;
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
