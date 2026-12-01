const resourceType = document.querySelector("#resource-type");
const capacity = document.querySelector("#resource-capacity");
if (resourceType && capacity) {
  const setDefault = () => { capacity.value = resourceType.selectedOptions[0].dataset.capacity; };
  if (!capacity.value) setDefault();
  resourceType.addEventListener("change", setDefault);
}
