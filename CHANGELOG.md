# smcavoy\.microcloud Release Notes

**Topics**

- <a href="#v0-1-0">v0\.1\.0</a>
    - <a href="#release-summary">Release Summary</a>
    - <a href="#new-modules">New Modules</a>

<a id="v0-1-0"></a>
## v0\.1\.0

<a id="release-summary"></a>
### Release Summary

The first release\. The role <code>microcloud</code> installs MicroCloud on a group of hosts\, forms the cluster and adds hosts\. Six modules read and change the parts of a MicroCloud\: <code>microcloud\_info</code> and <code>microcloud\_preseed</code> for MicroCloud\, <code>microceph\_info</code>\, <code>microceph\_disk</code> and <code>microceph\_service</code> for MicroCeph\, and <code>microovn\_info</code> for MicroOVN\.

<a id="new-modules"></a>
### New Modules

* smcavoy\.microcloud\.microceph\_disk \- Add a disk of the host to MicroCeph as an OSD\, or remove it\.
* smcavoy\.microcloud\.microceph\_info \- Read the state of MicroCeph on a host\.
* smcavoy\.microcloud\.microceph\_service \- Enable or disable a MicroCeph service on a host\.
* smcavoy\.microcloud\.microcloud\_info \- Read the state of MicroCloud on a host\.
* smcavoy\.microcloud\.microcloud\_preseed \- Form a MicroCloud or add hosts to it\.
* smcavoy\.microcloud\.microovn\_info \- Read the state of MicroOVN on a host\.
