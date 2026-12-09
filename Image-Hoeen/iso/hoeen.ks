# Hoeen OS's installer (build-iso.sh puts this into Fedora's network install image): Fedora's installer, Anaconda,
# puts Hoeen's image from its registry onto the disk. It asks for the language, the disk (and whether to encrypt it)
# and, without a cable, the network; the user, the computer's name and the rest are asked at the first start, by
# Hoeen's own setup. A computer with an NVIDIA graphics card is switched to the image with NVIDIA's driver by Hoeen's
# update service afterwards, which also has the driver's key enrolled.

# the newest Hoeen, over HTTPS from Hoeen's registry (the installer has no policy for Hoeen's signatures: the system
# checks them from its first update on, see below)
ostreecontainer --url=ghcr.io/hoeenos/hoeen:latest --transport=registry --no-signature-verification
# no root password: the first user is an administrator
rootpw --lock

%post --erroronfail
# updates from Hoeen's registry, and only with Hoeen's signature (the image's /etc/containers/policy.json)
bootc switch --mutate-in-place --enforce-container-sigpolicy --transport registry ghcr.io/hoeenos/hoeen:latest
%end
