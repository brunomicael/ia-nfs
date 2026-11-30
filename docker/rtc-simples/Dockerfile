# Calculadora RTC – Simples Nacional (Receita Federal, MIT), offline profile.
# Build context: ./government (the pinned submodules; never modified).
#   - calculadora-rtc-simples-nacional @ 1.0.2 -> the API (Java 25, Spring Boot)
#   - calculadora-rtc-regime-regular  @ 1.7.3 -> only flyway/, which generates the SQLite base
# Steps follow the upstream README (sections 3 and 6).

# The upstream Maven Wrapper ships without maven-wrapper.jar, so use an official Maven + JDK 25
# image instead of ./mvnw (same Maven 3.9 line the wrapper pins).
FROM maven:3.9-eclipse-temurin-25 AS build
WORKDIR /build
COPY calculadora-rtc-simples-nacional/ ./
COPY calculadora-rtc-regime-regular/flyway/ ./flyway/
RUN mkdir -p calculadora/db \
 && mvn -B -q -DskipTests package \
 && mvn -B -q flyway:migrate -Dflyway.configFiles=./flyway/flyway-pro.conf --errors \
 && test -s calculadora/db/calculadora-pro.db

FROM eclipse-temurin:25-jre
RUN apt-get update && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /build/target/api-simples-nacional.jar ./api-simples-nacional.jar
COPY --from=build /build/calculadora/db/calculadora-pro.db ./calculadora/db/calculadora-pro.db
# Keep the offline install from calling the online Receita installation (/versao/status).
ENV TZ=America/Sao_Paulo VERSAO_URL=http://127.0.0.1:1/disabled DB_DOWNLOAD_URL=
EXPOSE 8082 9103
# -XX:-UseBASE64Intrinsics: OpenJDK advisory mitigation adopted upstream in 1.0.1.
ENTRYPOINT ["java", "-XX:-UseBASE64Intrinsics", "-Dspring.profiles.active=offline", "-jar", "api-simples-nacional.jar"]
